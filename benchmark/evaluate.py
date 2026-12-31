"""Measures detection quality against labelled data.

    python benchmark/evaluate.py            # Scores, and every error outside the test set
    python benchmark/evaluate.py --check    # Fail if a score is below baseline.json
    python benchmark/evaluate.py --update   # Accept the current scores as the baseline

Add --ner to include the name model. It has its own baseline, baseline-ner.json.

Sections:
    hard cells      ground_truth.csv, single cells picked to be difficult
    dev text        text_dev.csv, sentences with names, brands and places
    test text       text_test.csv, the same with other sentences, held out
    dev columns     findings for whole tables, as the scanner reports them
    dev cells       the same tables, cell by cell
    test columns    held-out tables: measure with these, but do not tune on them
    test cells
    test2 columns   a second held-out set, focused on SSNs and children's birth dates
    test2 cells

F2 combines precision and recall and gives recall more weight, because missed sensitive data is
worse than a false alarm. --check looks at recall and F2, so a change may trade a little precision
for recall, but not the other way around.
"""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from dspm import Confidence, DataType, detect, scan_csv
from dspm.headers import NO_HEADER, read_header
from dspm.ner import NameModel, needs_model

HERE = Path(__file__).parent
TYPES = [t.value for t in DataType]
LEVELS = {"low": Confidence.LOW, "medium": Confidence.MEDIUM}


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def parse_labels(text):
    labels = set(filter(None, text.split("|")))
    if labels - set(TYPES):
        raise ValueError("Unknown label: {}".format(text))
    return labels


def detect_cells(cells, model):
    """Takes (where, value, hints, expected) and yields (where, expected, found)."""
    cells = list(cells)
    matches = [detect(value, hints) for _, value, hints, _ in cells]
    if model:
        waiting = [
            i for i, (_, value, hints, _) in enumerate(cells) if needs_model(value, hints, matches[i])
        ]
        for i, names in zip(waiting, model.find([cells[i][1] for i in waiting])):
            matches[i] = matches[i] + names
    for (where, _, _, expected), found in zip(cells, matches):
        yield where, expected, confidences(found)


def single_cells(name):
    for header, value, expected, note in read_rows(HERE / name)[1:]:
        where = "{}: {}".format(header, value) + ("  ({})".format(note) if note else "")
        yield where, value, read_header(header), parse_labels(expected)


def confidences(matches):
    found = {}
    for m in matches:
        found[m.data_type.value] = max(m.confidence, found.get(m.data_type.value, m.confidence))
    return found


def tables(split):
    for labels_path in sorted((HERE / "tables" / split).glob("*.labels.csv")):
        path = labels_path.with_name(labels_path.name.replace(".labels", ""))
        labels = read_rows(labels_path)
        rows = read_rows(path)
        has_header = rows[0] == labels[0]
        yield path, labels[0], has_header, rows[1:] if has_header else rows, labels[1:]


def table_columns(split, model=None):
    for path, names, _, _, labels in tables(split):
        findings = scan_csv(path, name_model=model).findings
        for i, name in enumerate(names):
            expected = set().union(*(parse_labels(row[i]) for row in labels))
            found = {f.data_type.value: f.confidence for f in findings if f.column_index == i + 1}
            yield "{} / {}".format(path.stem, name), expected, found


def table_cells(split):
    for path, names, has_header, rows, labels in tables(split):
        hints = [read_header(name) if has_header else NO_HEADER for name in names]
        for row, row_labels in zip(rows, labels):
            for name, hint, value, label in zip(names, hints, row, row_labels):
                where = "{} / {}: {}".format(path.stem, name, value)
                yield where, value, hint, parse_labels(label)


SECTIONS = {
    "hard cells": lambda model: detect_cells(single_cells("ground_truth.csv"), model),
    "dev text": lambda model: detect_cells(single_cells("text_dev.csv"), model),
    "test text": lambda model: detect_cells(single_cells("text_test.csv"), model),
    "dev columns": lambda model: table_columns("dev", model),
    "dev cells": lambda model: detect_cells(table_cells("dev"), model),
    "test columns": lambda model: table_columns("test", model),
    "test cells": lambda model: detect_cells(table_cells("test"), model),
    "test2 columns": lambda model: table_columns("test2", model),
    "test2 cells": lambda model: detect_cells(table_cells("test2"), model),
}


def evaluate(items, level):
    counts = {t: Counter() for t in TYPES}
    errors = []
    for where, expected, found in items:
        actual = {t for t, confidence in found.items() if confidence >= level}
        for outcome, types in (
            ("TP", expected & actual), ("FP", actual - expected), ("FN", expected - actual)
        ):
            for data_type in sorted(types):
                counts[data_type][outcome] += 1
                if outcome != "TP":
                    errors.append("{} {:<14} {}".format(outcome, data_type, where))
    counts["all"] = sum(counts.values(), Counter())
    return counts, errors


def score(c):
    reported, real = c["TP"] + c["FP"], c["TP"] + c["FN"]
    precision = c["TP"] / reported if reported else 1.0
    recall = c["TP"] / real if real else 1.0
    f2 = 5 * precision * recall / (4 * precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f2": round(f2, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-errors", type=int, default=30, help="errors to list per section")
    parser.add_argument("--show-test-errors", action="store_true",
                        help="list test-set errors; do not tune the rules on them")
    parser.add_argument("--ner", action="store_true", help="include the name model")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail if recall or F2 is below the baseline")
    mode.add_argument("--update", action="store_true", help="save the scores as the baseline")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")

    model = NameModel() if args.ner else None
    baseline = HERE / ("baseline-ner.json" if args.ner else "baseline.json")
    scores = {}
    for section, load in SECTIONS.items():
        items = list(load(model))
        results = {name: evaluate(items, level) for name, level in LEVELS.items()}
        print("\n{:<16}{:^35}{:^35}".format(section.upper(), "all findings", "medium and high only"))
        print("{:<16}".format("") + "{:>10}{:>8}{:>6}{:>5}{:>5} ".format("PRECISION", "RECALL", "F2", "FP", "FN") * 2)
        for data_type in TYPES + ["all"]:
            line = "{:<16}".format(data_type)
            for name, (counts, _) in results.items():
                c, s = counts[data_type], score(counts[data_type])
                scores.setdefault(section, {}).setdefault(name, {})[data_type] = s
                line += "{:>10.2f}{:>8.2f}{:>6.2f}{:>5}{:>5} ".format(
                    s["precision"], s["recall"], s["f2"], c["FP"], c["FN"])
            print(line.rstrip())
        errors = results["low"][1]
        if errors and (args.show_test_errors or not section.startswith("test")):
            print("  " + "\n  ".join(errors[:args.max_errors]))
            if len(errors) > args.max_errors:
                print("  ... and {} more".format(len(errors) - args.max_errors))

    if args.update:
        baseline.write_text(json.dumps(scores, indent=2) + "\n", encoding="utf-8")
        print("\nBaseline updated.")
    if args.check:
        drops = [
            "{}, {}, {} {}: {} -> {}".format(section, level, data_type, metric, old, new)
            for section, levels in json.loads(baseline.read_text(encoding="utf-8")).items()
            for level, types in levels.items()
            for data_type, metrics in types.items()
            for metric, old in metrics.items()
            if metric != "precision"
            for new in [scores[section][level][data_type][metric]]
            if new < old
        ]
        if drops:
            print("\nBelow the baseline:\n  " + "\n  ".join(drops))
            return 1
        print("\nNo score is below the baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
