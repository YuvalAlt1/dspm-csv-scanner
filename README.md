# DSPM CSV Scanner

A small data security posture management (DSPM) tool. It scans a CSV file and reports which columns hold sensitive data, how much of it there is, and how serious it is.

It runs locally, needs Python 3.9 or later, and has no other dependencies. Reports contain masked samples only, never the original values.

## What it finds

| Type | Severity | How it is recognised |
| --- | --- | --- |
| US social security number | Critical | `AAA-GG-SSSS` format, excluding numbers that are never issued. Nine bare digits count only under an SSN header or after a label such as "SSN:". |
| Credit card number | Critical | Card network prefix, length and Luhn checksum |
| Date of birth | High | A real, plausible date with a header or nearby text such as "DOB" or "born on" |
| Person name | Medium | Column header, or a common first name followed by a surname |
| Email | Medium | Address format |
| Phone number | Medium | International, US and separated local formats. Bare digits count only under a phone header. |

Values inside free text, such as a notes column, are found too.

## Install

```
git clone <repository URL>
cd dspm-csv-scanner
python -m pip install .
```

## Use

```
dspm examples/customers.csv
```

```
File:      examples/customers.csv
Scanned:   5 rows, 10 columns
Severity:  CRITICAL

COLUMN         TYPE           SEVERITY  CONFIDENCE  CELLS  COVERAGE  MASKED SAMPLE
ssn            us_ssn         critical  high        3      100%      ***-**-****
card_number    credit_card    critical  high        4      100%      ****1111
date_of_birth  date_of_birth  high      high        4      100%      1988-**-**
...
```

Coverage is the share of the column's non-empty cells that hold that type.

| Option | Purpose |
| --- | --- |
| `-f json` | Write the report as JSON |
| `-o FILE` | Save the report to a file |
| `--delimiter ";"` | Set the delimiter (`tab` for tabs). Detected by default. |
| `--encoding cp1252` | Set the encoding. The default is UTF-8. |
| `--header`, `--no-header` | Say whether the first row is a header. Detected by default. |

The exit code is 0 when the scan completes, whether or not it finds anything, and 2 on an error.

From Python:

```python
from dspm import scan_csv

result = scan_csv("examples/customers.csv")
for finding in result.findings:
    print(finding.column, finding.data_type.value, finding.confidence.name)
```

## Detection quality

`benchmark/ground_truth.csv` holds 162 hand-labelled cells, including deliberately hard ones: order numbers that pass the card checksum, products under a `name` header, dates that are not birth dates.

| Type | Precision | Recall | F1 |
| --- | --- | --- | --- |
| Person name | 0.83 | 0.80 | 0.81 |
| Email | 0.90 | 0.82 | 0.86 |
| Credit card number | 0.92 | 1.00 | 0.96 |
| Date of birth | 1.00 | 0.87 | 0.93 |
| Phone number | 0.83 | 0.83 | 0.83 |
| US social security number | 0.91 | 1.00 | 0.95 |

These scores count findings at every confidence level. Counting only medium and high confidence raises precision to 1.00 for cards, phones and SSNs, and lowers recall for names (0.63) and SSNs (0.90).

The set is small and synthetic, and the rules were tuned on it, so the scores are for comparing versions of the scanner. They do not predict accuracy on real data. That would need a separate labelled sample that the rules were never tuned on.

```
python benchmark/evaluate.py            # Scores and every error
python benchmark/evaluate.py --check    # Fails if precision or recall drops; runs in CI
python benchmark/evaluate.py --update   # Accepts the current scores as the new baseline
```

## Limits

- Detection is based on rules, so expect some misses and false alarms. A clean report does not prove that a file has no sensitive data.
- Names are the hardest type. Without a helpful header, only common first names written in Latin letters are recognised.
- Under a vague header such as `name`, any name-like text is reported, with low confidence if it has no common first name.
- In a file without headers, every plausible full date is reported as a possible date of birth, with low confidence.
- Headers are understood in English only.
- In columns that look like IDs, such as `order_id` or `part_no`, values shaped like a card, phone or SSN are reported with low confidence.
- Column headers appear in reports as they are in the file.

## Development

```
python -m pip install -e .
python -m unittest discover -s tests
```

All data in `examples/` and `benchmark/` is made up. Git ignores other CSV files so that real data is not committed by accident.
