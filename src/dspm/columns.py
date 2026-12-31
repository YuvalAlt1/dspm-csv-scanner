"""Column-level scoring: judges a column by all of its values together.

One cell is often ambiguous. A 16-digit order number passes the card checks about 3% of the time,
so one match means little, but a column where every value passes is not a coincidence. The same
reasoning works against a finding, and it can find types that no single cell gives away, such as
birth dates under a header the scanner does not understand.

Missing sensitive data is worse than a false alarm, so a column can lower the confidence of a
finding but never remove it.

A header that names the type directly always wins, so these rules only cover the other columns.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Set

from .detectors import (
    SSN_MASK, Confidence, DataType, card_network, luhn_valid, mask_name, mask_phone, parse_cell_date, ssn_valid
)
from .headers import HeaderHints
from .names import COMMON_FIRST_NAMES

MIN_CELLS = 20  # Below this, a pattern in the column could be chance.
_MAIN_SHARE = 0.8  # The share of filled cells that must have the format being judged.
_MAX_DISTINCT = 10000  # Limits memory on large files.
_MAX_SAMPLES = 3

_LONG_NUMBER = re.compile(r"[0-9]{13,19}")
_SSN_SHAPE = re.compile(r"([0-9]{3})-([0-9]{2})-([0-9]{4})")
_PHONE_SHAPE = re.compile(r"[0-9]{3}[-. ][0-9]{3}[-. ][0-9]{4}")
_BARE_SSN = re.compile(r"[0-9]{7,9}")  # Spreadsheets drop leading zeros.
_TEN_DIGITS = re.compile(r"[0-9]{10}")
_US_PHONE_DIGITS = re.compile(r"[2-9][0-9]{2}[2-9][0-9]{6}")
_NAME_SHAPE = re.compile(r"[^\W\d_a-z][^\W\d_]+(?:,? [^\W\d_]+\.?){0,3}")


@dataclass
class Candidate:
    """Cells that fit a type, kept in case the whole column supports it."""

    cells: int = 0
    first_row: int = 0
    samples: List[str] = field(default_factory=list)

    def add(self, row: int, masked: str) -> None:
        self.cells += 1
        self.first_row = self.first_row or row
        if len(self.samples) < _MAX_SAMPLES and masked not in self.samples:
            self.samples.append(masked)


@dataclass(frozen=True)
class Verdict:
    """What the column as a whole says about one type."""

    confidence: Confidence
    evidence: str
    candidate: Optional[Candidate] = None  # Replaces the per-cell counts when present.


class ColumnProfile:
    def __init__(self, hints: HeaderHints):
        self.hints = hints
        self.filled = 0
        self.shapes: Counter = Counter()
        self.valid: Counter = Counter()
        self.area_codes: Set[str] = set()
        self.ssn_areas: Set[str] = set()
        self.birth_years: Counter = Counter()
        self.names: Set[str] = set()
        self.candidates = {
            t: Candidate()
            for t in (
                DataType.PERSON_NAME, DataType.DATE_OF_BIRTH, DataType.PHONE_NUMBER, DataType.US_SSN
            )
        }

    def observe(self, cell: str, row: int) -> None:
        self.filled += 1
        value = cell.strip()
        if value[0].isdigit():
            self._observe_number(value, row)
        elif not self.hints.not_name and len(value) <= 60 and _NAME_SHAPE.fullmatch(value):
            self.shapes["name"] += 1
            self.candidates[DataType.PERSON_NAME].add(row, mask_name(value))
            if len(self.names) < _MAX_DISTINCT:
                self.names.add(value.lower())

    def _observe_number(self, value: str, row: int) -> None:
        if _LONG_NUMBER.fullmatch(value):
            self.shapes["card"] += 1
            self.valid["card"] += bool(card_network(value)) and luhn_valid(value)
            return
        if _TEN_DIGITS.fullmatch(value):
            self.shapes["ten_digits"] += 1
            if _US_PHONE_DIGITS.fullmatch(value):
                self.valid["ten_digits"] += 1
                self.area_codes.add(value[:3])
                self.candidates[DataType.PHONE_NUMBER].add(row, mask_phone(value))
            return
        ssn = _SSN_SHAPE.fullmatch(value)
        if ssn:
            self.shapes["ssn"] += 1
            self.valid["ssn"] += ssn_valid(*ssn.groups())
            return
        if _PHONE_SHAPE.fullmatch(value):
            self.shapes["phone"] += 1
            self.valid["phone"] += bool(_US_PHONE_DIGITS.fullmatch(re.sub(r"[-. ]", "", value)))
            return
        if _BARE_SSN.fullmatch(value):
            number = value.zfill(9)
            self.shapes["bare_ssn"] += 1
            self.shapes["nine_digits"] += len(value) == 9
            if ssn_valid(number[:3], number[3:5], number[5:]):
                self.valid["bare_ssn"] += 1
                self.ssn_areas.add(number[:3])
                self.candidates[DataType.US_SSN].add(row, SSN_MASK)
            # No return: eight digits can also be a date such as 19900131.
        day = parse_cell_date(value)
        if day:
            self.shapes["date"] += 1
            self.birth_years[day.year] += 1
            self.candidates[DataType.DATE_OF_BIRTH].add(row, "{}-**-**".format(day.year))

    def _mostly(self, shape: str) -> bool:
        count = self.shapes[shape]
        return count >= MIN_CELLS and count >= self.filled * _MAIN_SHARE

    def _valid_share(self, shape: str) -> float:
        return self.valid[shape] / self.shapes[shape]

    def verdicts(self) -> Dict[DataType, Verdict]:
        found = {
            DataType.CREDIT_CARD: self._judge_cards(),
            DataType.US_SSN: self._judge_ssns(),
            DataType.PHONE_NUMBER: self._judge_phones(),
            DataType.DATE_OF_BIRTH: self._judge_dates(),
            DataType.PERSON_NAME: self._judge_names(),
        }
        return {data_type: verdict for data_type, verdict in found.items() if verdict}

    def _judge_cards(self) -> Optional[Verdict]:
        if self.hints.card or not self._mostly("card"):
            return None
        share = self._valid_share("card")
        evidence = "{:.0%} of the long numbers pass the card checks".format(share)
        if share >= 0.95:
            return Verdict(Confidence.HIGH, evidence)
        # Chance alone gives 3% to 10%.
        return Verdict(Confidence.LOW, evidence) if share < 0.5 else None

    def _judge_ssns(self) -> Optional[Verdict]:
        if self.hints.ssn:
            return None
        if self._mostly("bare_ssn"):
            return self._judge_bare_ssns()
        if not self._mostly("ssn"):
            return None
        share = self._valid_share("ssn")
        evidence = "{:.0%} of the values are in the ranges used for SSNs".format(share)
        # About 11% of random values fall outside the issued ranges.
        if share < 0.97:
            return Verdict(Confidence.LOW, evidence)
        return Verdict(Confidence.HIGH, evidence) if self.shapes["ssn"] >= 40 else None

    def _judge_bare_ssns(self) -> Optional[Verdict]:
        # About 10% of SSNs start with a zero. More short values than that means another kind of number.
        mostly_nine = self.shapes["nine_digits"] >= self.shapes["bare_ssn"] * 0.75
        share = self._valid_share("bare_ssn")
        # Sequential IDs can all look valid, but they share their first digits.
        if not mostly_nine or share < 0.97 or len(self.ssn_areas) < 10:
            return None
        evidence = "{:.0%} of the nine-digit values are in the ranges used for SSNs".format(share)
        return Verdict(Confidence.LOW, evidence, self.candidates[DataType.US_SSN])

    def _judge_phones(self) -> Optional[Verdict]:
        if self.hints.phone:
            return None
        if self._mostly("phone"):
            share = self._valid_share("phone")
            evidence = "{:.0%} of the values are valid US phone numbers".format(share)
            # About 36% of random values are not valid.
            return Verdict(Confidence.HIGH if share >= 0.95 else Confidence.LOW, evidence)
        if self._mostly("ten_digits") and not self.hints.identifier:
            share = self._valid_share("ten_digits")
            # Sequential IDs can all look valid, but they share their first digits.
            if share >= 0.95 and len(self.area_codes) >= 5:
                evidence = "{:.0%} of the values are valid US phone numbers".format(share)
                return Verdict(Confidence.MEDIUM, evidence, self.candidates[DataType.PHONE_NUMBER])
        return None

    def _judge_dates(self) -> Optional[Verdict]:
        if self.hints.dob or self.hints.event_date or not self._mostly("date"):
            return None
        this_year = date.today().year
        ages = sorted(this_year - year for year in self.birth_years.elements())
        adults = sum(16 <= age <= 105 for age in ages) / len(ages)
        spread = ages[int(len(ages) * 0.9)] - ages[int(len(ages) * 0.1)]
        # People in business records are nearly all adults of many ages. Dates of events bunch up
        # in recent years.
        if adults >= 0.95 and spread >= 20:
            evidence = "the dates match the ages of adults ({} to {})".format(ages[0], ages[-1])
            return Verdict(Confidence.MEDIUM, evidence, self.candidates[DataType.DATE_OF_BIRTH])
        if adults < 0.1:
            return Verdict(Confidence.LOW, "the dates are recent, so only children's birth dates would fit")
        return None

    def _judge_names(self) -> Optional[Verdict]:
        if self.hints.strong_name or self.hints.not_name or not self._mostly("name"):
            return None
        known = sum(
            not COMMON_FIRST_NAMES.isdisjoint(re.findall(r"[^\W\d_]+", name)) for name in self.names
        )
        share = known / len(self.names)
        evidence = "{:.0%} of the distinct values contain a common first name".format(share)
        if known >= 5 and share >= 0.2:
            confidence = Confidence.HIGH if share >= 0.4 else Confidence.MEDIUM
            return Verdict(confidence, evidence, self.candidates[DataType.PERSON_NAME])
        return Verdict(Confidence.LOW, evidence) if share < 0.05 else None
