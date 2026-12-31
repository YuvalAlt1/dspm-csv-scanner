"""Command line interface."""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from .ner import ModelNotInstalled, NameModel
from .report import to_json, to_text
from .scanner import ScanError, scan_csv


def _delimiter(value: str) -> str:
    value = "\t" if value in ("\\t", "tab") else value
    if len(value) != 1:
        raise argparse.ArgumentTypeError("must be a single character, or 'tab'")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dspm", description="Find sensitive data in a CSV file.")
    parser.add_argument("csv_file", help="the CSV file to scan")
    parser.add_argument("-f", "--format", choices=("text", "json"), default="text")
    parser.add_argument("-o", "--output", help="write the report to this file")
    parser.add_argument("--delimiter", type=_delimiter, help="default: detected")
    parser.add_argument("--encoding", help="default: UTF-8, or UTF-16 if the file is marked as such")
    header = parser.add_mutually_exclusive_group()
    header.add_argument("--header", dest="has_header", action="store_true", default=None,
                        help="the first row is a header (default: detected)")
    header.add_argument("--no-header", dest="has_header", action="store_false",
                        help="the first row is data")
    ner = parser.add_mutually_exclusive_group()
    ner.add_argument("--ner", dest="ner", action="store_true", default=None,
                     help="look for names in free text with a language model, and fail if it is "
                          "not installed (default: use it if installed)")
    ner.add_argument("--no-ner", dest="ner", action="store_false",
                     help="use the rules only, which is faster")
    return parser


def _name_model(wanted: Optional[bool]) -> Optional[NameModel]:
    if wanted is False:
        return None
    try:
        return NameModel()
    except ModelNotInstalled:
        if wanted:
            raise
        print("note: the optional name model is not installed, so many names in free text will be "
              "missed. See the README, or pass --no-ner to hide this note.", file=sys.stderr)
        return None


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.output and Path(args.output).resolve() == Path(args.csv_file).resolve():
        print("error: --output would overwrite the file being scanned", file=sys.stderr)
        return 2
    try:
        model = _name_model(args.ner)
        result = scan_csv(args.csv_file, args.delimiter, args.encoding, args.has_header, model)
    except (ScanError, ModelNotInstalled) as e:
        print("error: {}".format(e), file=sys.stderr)
        return 2

    report = to_json(result) if args.format == "json" else to_text(result)
    if args.output:
        try:
            Path(args.output).write_text(report + "\n", encoding="utf-8")
        except OSError as e:
            print("error: cannot write {}: {}".format(args.output, e.strerror), file=sys.stderr)
            return 2
    else:
        # A Windows console may not support every character found in a header.
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="replace")
        print(report)
    return 0
