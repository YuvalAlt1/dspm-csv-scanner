"""Measures detection quality against hand-labelled cells.

    python benchmark/evaluate.py            # Precision, recall and every error
    python benchmark/evaluate.py --check    # Fail if a score is below baseline.json
    python benchmark/evaluate.py --update   # Accept the current scores as the baseline
"""

import argparse
import csv
import json
import sys
from pathlib import Path

from dspm.detectors import Confidence, DataType, detect
from dspm.headers import read_header

HERE = Path(__file__).parent
BASELINE = HERE / "baseline.json"
LEVELS = {level.name.lower(): level for level in Confidence}


def evaluate(min_confidence):
    counts = {t.value: {"tp": 0, "fp": 0, "fn": 0} for t in DataType}
    errors = []
    with (HERE / "ground_truth.csv").open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            expected = set(filter(None, row["expected"].split("|")))
            unknown = expected - set(counts)
            if unknown:
                raise ValueError("Unknown types in ground_truth.csv: {}".format(sorted(unknown)))
            matches = detect(row["value"], read_header(row["header"]))
            actual = {m.data_type.value for m in matches if m.confidence >= min_confidence}
            for outcome, found in (
                ("tp", expected & actual), ("fp", actual - expected), ("fn", expected - actual)
            ):
                for data_type in sorted(found):
                    counts[data_type][outcome] += 1
                    if outcome != "tp":
                        errors.append((outcome.upper(), data_type, row))
    return counts, errors


def score(c):
    precision = c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else 0.0
    recall = c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-confidence", choices=LEVELS, default="low")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fail if a score is below the baseline")
    mode.add_argument("--update", action="store_true", help="save the scores as the baseline")
    args = parser.parse_args()
    if (args.check or args.update) and args.min_confidence != "low":
        parser.error("the baseline covers all confidence levels; drop --min-confidence")
    sys.stdout.reconfigure(errors="replace")

    counts, errors = evaluate(LEVELS[args.min_confidence])
    scores = {data_type: score(c) for data_type, c in counts.items()}

    print("{:<15}{:>10}{:>8}{:>7}{:>5}{:>5}{:>5}".format("TYPE", "PRECISION", "RECALL", "F1", "TP", "FP", "FN"))
    for data_type, s in scores.items():
        c = counts[data_type]
        print("{:<15}{:>10.2f}{:>8.2f}{:>7.2f}{:>5}{:>5}{:>5}".format(
            data_type, s["precision"], s["recall"], s["f1"], c["tp"], c["fp"], c["fn"]))

    print("\nErrors:")
    for outcome, data_type, row in errors:
        note = "  ({})".format(row["note"]) if row["note"] else ""
        print("  {} {:<14} {}: {}{}".format(outcome, data_type, row["header"], row["value"], note))

    if args.update:
        BASELINE.write_text(json.dumps(scores, indent=2) + "\n", encoding="utf-8")
        print("\nBaseline updated.")
    if args.check:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        drops = [
            "{} {}: {} -> {}".format(data_type, metric, old[metric], scores[data_type][metric])
            for data_type, old in baseline.items()
            for metric in ("precision", "recall")
            if scores[data_type][metric] < old[metric]
        ]
        if drops:
            print("\nBelow the baseline:\n  " + "\n  ".join(drops))
            return 1
        print("\nNo score is below the baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
