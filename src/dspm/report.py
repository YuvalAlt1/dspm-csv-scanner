"""Renders scan results as text or JSON. Only masked samples are ever included."""

import json
from typing import List

from .scanner import ScanResult


def to_json(result: ScanResult) -> str:
    data = {
        "file": result.path,
        "rows": result.rows,
        "columns": result.columns,
        "has_header": result.has_header,
        "severity": result.severity,
        "findings": [
            {
                "column": f.column,
                "column_index": f.column_index,
                "type": f.data_type.value,
                "severity": f.severity,
                "confidence": f.confidence.name.lower(),
                "cells": f.cells,
                "coverage": round(f.coverage, 4),
                "first_row": f.first_row,
                "masked_samples": f.samples,
                "evidence": f.evidence,
            }
            for f in result.findings
        ],
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def _column_label(name: str) -> str:
    # Headers come from the scanned file, so they may hold line breaks or terminal escape codes.
    name = "".join(c if c.isprintable() else " " for c in name)
    return name if len(name) <= 30 else name[:27] + "..."


def to_text(result: ScanResult) -> str:
    lines = [
        "File:      {}".format(result.path),
        "Scanned:   {} rows, {} columns{}".format(
            result.rows, result.columns, "" if result.has_header else " (no header row)"
        ),
        "Severity:  {}".format(result.severity.upper()),
        "",
    ]
    if not result.findings:
        return "\n".join(lines + ["No sensitive data found."])

    table: List[List[str]] = [
        ["COLUMN", "TYPE", "SEVERITY", "CONFIDENCE", "CELLS", "COVERAGE", "MASKED SAMPLE"]
    ]
    for f in result.findings:
        table.append(
            [
                _column_label(f.column),
                f.data_type.value,
                f.severity,
                f.confidence.name.lower(),
                str(f.cells),
                "{:.0%}".format(f.coverage),
                f.samples[0],
            ]
        )
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    for row in table:
        lines.append("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
    evidence = [f for f in result.findings if f.evidence]
    if evidence:
        lines += ["", "Judged by the whole column:"]
        lines += [
            "  {} ({}): {}".format(_column_label(f.column), f.data_type.value, f.evidence)
            for f in evidence
        ]
    return "\n".join(lines)
