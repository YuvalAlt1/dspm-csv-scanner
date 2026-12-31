"""Streams a CSV file through the detectors and summarises the results per column."""

import csv
import itertools
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from .columns import ColumnProfile
from .detectors import Confidence, DataType, Match, detect, looks_like_data
from .headers import NO_HEADER, HeaderHints, read_header
from .ner import BATCH_SIZE, NameModel, needs_model

SEVERITY = {
    DataType.US_SSN: "critical",
    DataType.CREDIT_CARD: "critical",
    DataType.DATE_OF_BIRTH: "high",
    DataType.PERSON_NAME: "medium",
    DataType.EMAIL: "medium",
    DataType.PHONE_NUMBER: "medium",
}
SEVERITY_ORDER = ("none", "medium", "high", "critical")

_MAX_SAMPLES = 3
_CONFIDENCE_SHARE = 0.2


class ScanError(Exception):
    """The file could not be scanned."""


@dataclass
class Finding:
    """One data type found in one column."""

    column: str
    column_index: int  # 1-based
    data_type: DataType
    cells: int = 0
    non_empty_cells: int = 0
    first_row: int = 0  # 1-based row in the file; a header is row 1
    samples: List[str] = field(default_factory=list)  # Masked
    confidence_counts: Counter = field(default_factory=Counter, repr=False)
    column_confidence: Optional[Confidence] = None
    evidence: Optional[str] = None  # Why the column as a whole changed the confidence

    @property
    def severity(self) -> str:
        return SEVERITY[self.data_type]

    @property
    def coverage(self) -> float:
        """Share of the column's non-empty cells that hold this data type."""
        return self.cells / self.non_empty_cells if self.non_empty_cells else 0.0

    @property
    def confidence(self) -> Confidence:
        """The column's verdict, or the highest level reached by a fifth of the matching cells."""
        if self.column_confidence is not None:
            return self.column_confidence
        reached = 0
        for level in sorted(Confidence, reverse=True):
            reached += self.confidence_counts[level]
            if reached and reached >= self.cells * _CONFIDENCE_SHARE:
                return level
        return Confidence.LOW


@dataclass
class ScanResult:
    path: str
    rows: int
    columns: int
    has_header: bool
    findings: List[Finding]

    @property
    def severity(self) -> str:
        return max((f.severity for f in self.findings), key=SEVERITY_ORDER.index, default="none")


def _detect_encoding(path: Path) -> str:
    with path.open("rb") as f:
        start = f.read(4)
    if start.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    return "utf-8-sig"


def _detect_delimiter(path: Path, encoding: str) -> str:
    """Picks the delimiter that splits the first rows most consistently."""
    best, best_score = ",", (0.0, 1)
    for delimiter in ",;\t|":
        with path.open(encoding=encoding, newline="") as f:
            rows = itertools.islice(csv.reader(f, delimiter=delimiter), 20)
            widths = Counter(len(row) for row in rows if row)
        if not widths:
            continue
        width, count = widths.most_common(1)[0]
        score = (count / sum(widths.values()), width)
        if width > 1 and score > best_score:
            best, best_score = delimiter, score
    return best


def _raise_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:  # The limit is a C long, which is 32-bit on Windows.
            limit //= 2


def scan_csv(
    path: Union[str, Path],
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    has_header: Optional[bool] = None,
    name_model: Optional[NameModel] = None,
) -> ScanResult:
    """Scans a CSV file. Options left as None are worked out from the file.

    With a name_model, names in free text are also looked for with NER.
    """
    path = Path(path)
    _raise_field_limit()
    try:
        encoding = encoding or _detect_encoding(path)
        delimiter = delimiter or _detect_delimiter(path, encoding)
        return _scan(path, delimiter, encoding, has_header, name_model)
    except UnicodeError as e:
        raise ScanError(
            "{} is not valid {}. Pass the right encoding, e.g. --encoding cp1252.".format(path, encoding)
        ) from e
    except LookupError as e:
        raise ScanError("Unknown encoding: {}".format(encoding)) from e
    except csv.Error as e:
        raise ScanError("{} could not be parsed as CSV: {}".format(path, e)) from e
    except OSError as e:
        raise ScanError("Cannot read {}: {}".format(path, e.strerror or e)) from e


def _apply_verdicts(
    index: int, label: str, profile: ColumnProfile, findings: Dict[Tuple[int, DataType], Finding]
) -> None:
    """Corrects the per-cell findings of one column with what the whole column shows."""
    for data_type, verdict in profile.verdicts().items():
        key = (index, data_type)
        if verdict.confidence is None:
            findings.pop(key, None)
            continue
        if verdict.candidate:
            c = verdict.candidate
            findings[key] = Finding(
                label, index + 1, data_type, c.cells, first_row=c.first_row, samples=c.samples
            )
        if key in findings:
            findings[key].column_confidence = verdict.confidence
            findings[key].evidence = verdict.evidence


class _Findings:
    """Collects matches into one finding per column and type."""

    def __init__(self) -> None:
        self.by_key: Dict[Tuple[int, DataType], Finding] = {}

    def add_cell(self, index: int, label: str, row: int, matches: List[Match]) -> None:
        best: Dict[DataType, Match] = {}
        for match in matches:
            current = best.get(match.data_type)
            if current is None or match.confidence > current.confidence:
                best[match.data_type] = match
        for data_type, match in best.items():
            finding = self.by_key.setdefault(
                (index, data_type), Finding(label, index + 1, data_type, first_row=row)
            )
            finding.cells += 1
            finding.first_row = min(finding.first_row, row)
            finding.confidence_counts[match.confidence] += 1
            if len(finding.samples) < _MAX_SAMPLES and match.masked not in finding.samples:
                finding.samples.append(match.masked)


def _scan(
    path: Path,
    delimiter: str,
    encoding: str,
    has_header: Optional[bool],
    name_model: Optional[NameModel],
) -> ScanResult:
    labels: List[str] = []
    hints: List[HeaderHints] = []
    profiles: List[ColumnProfile] = []
    collected = _Findings()
    waiting: List[Tuple[int, int, str]] = []  # Column, row and text for the name model
    rows = 0
    started = False

    def run_model() -> None:
        for (i, row_number, _), names in zip(waiting, name_model.find([t for _, _, t in waiting])):
            collected.add_cell(i, labels[i], row_number, names)
        waiting.clear()

    with path.open(encoding=encoding, newline="") as f:
        for row_number, row in enumerate(csv.reader(f, delimiter=delimiter), start=1):
            if not any(cell.strip() for cell in row):
                continue
            if not started:
                started = True
                if has_header is None:
                    has_header = not any(looks_like_data(cell) for cell in row)
                if has_header:
                    labels = [c.strip() or "column_{}".format(i) for i, c in enumerate(row, 1)]
                    hints = [read_header(c) for c in row]
                    profiles = [ColumnProfile(h) for h in hints]
                    continue

            rows += 1
            while len(labels) < len(row):  # No header, or a row longer than the header.
                labels.append("column_{}".format(len(labels) + 1))
                hints.append(NO_HEADER)
                profiles.append(ColumnProfile(NO_HEADER))

            for i, cell in enumerate(row):
                if not cell.strip():
                    continue
                profiles[i].observe(cell, row_number)
                matches = detect(cell, hints[i])
                collected.add_cell(i, labels[i], row_number, matches)
                if name_model and needs_model(cell, hints[i], matches):
                    waiting.append((i, row_number, cell))
                    if len(waiting) >= BATCH_SIZE:
                        run_model()

    if waiting:
        run_model()
    findings = collected.by_key
    for i, profile in enumerate(profiles):
        _apply_verdicts(i, labels[i], profile, findings)
    for (i, _), finding in findings.items():
        finding.non_empty_cells = profiles[i].filled
    ordered = sorted(
        findings.values(),
        key=lambda f: (-SEVERITY_ORDER.index(f.severity), f.column_index, f.data_type.value),
    )
    return ScanResult(str(path), rows, len(labels), bool(has_header), ordered)
