# DSPM CSV Scanner

A small data security posture management (DSPM) tool. It scans a CSV file and reports which columns hold sensitive data, how much of it there is, and how serious it is.

It runs locally, needs Python 3.9 or later, and has no other required dependencies. Reports contain masked samples only, never the original values.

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
| `--ner` | Also look for names in free text with a language model. See below. |

The exit code is 0 when the scan completes, whether or not it finds anything, and 2 on an error.

From Python:

```python
from dspm import scan_csv

result = scan_csv("examples/customers.csv")
for finding in result.findings:
    print(finding.column, finding.data_type.value, finding.confidence.name)
```

## Column-level scoring

A single cell is often ambiguous, so columns with at least 20 values are also judged as a whole:

- **Cards:** a random 16-digit number passes the card checks 3% to 10% of the time. If nearly all values pass, the column holds cards. If few do, the matches are kept with low confidence.
- **SSNs and phones:** about 11% of random SSN-shaped values and 36% of random phone-shaped values fall outside the valid ranges. Part numbers give themselves away like this.
- **Dates of birth:** dates that match the ages of adults are reported even when the header is unclear or in another language.
- **Names:** a column where many values contain a common first name is reported as names, including the uncommon ones.

A header that names the type directly always takes priority. The report says when, and why, a column was judged this way.

## Names in free text (optional)

The rules only know common first names, so they miss most names in sentences. `--ner` adds a named entity recognition model, spaCy's `en_core_web_md`, which also runs locally:

```
python -m pip install ".[ner]"
python -m spacy download en_core_web_md
dspm notes.csv --ner
```

It only reads sentence-like cells in which the rules found no name. Results for names on the held-out data:

| | Rules only | With `--ner` |
| --- | --- | --- |
| Sentences: recall | 0.25 | **0.89** |
| Sentences: precision | **1.00** | 0.88 |
| Table columns: recall | 0.81 | 0.81 |
| Table columns: precision | **0.90** | 0.74 |

It is off by default because of this trade-off. Use it for files with notes, comments or messages. In ordinary tables it finds no more name columns and flags some that hold no names. It is also slower: 10,000 rows of notes took 6 seconds instead of 0.2. The model is trained on English.

## Detection quality

The benchmark has four parts:

- **Hard cells** (`ground_truth.csv`): 162 hand-written cells picked to be difficult.
- **Sentences** (`text_dev.csv`, `text_test.csv`): 300 each, with names from eight locales and brands and places as traps. The test sentences are held out from tuning.
- **Dev tables:** 6 generated tables for tuning the rules.
- **Test tables:** 12 generated tables with other schemas and languages, held out from tuning. They were committed before column-level scoring was written.

Results for whole columns on the test tables without `--ner`, counting medium and high confidence findings:

| Type | Precision | Recall |
| --- | --- | --- |
| Person name | 0.90 | 0.81 |
| Email | 1.00 | 1.00 |
| Credit card number | 1.00 | 1.00 |
| Date of birth | 1.00 | 1.00 |
| Phone number | 1.00 | 1.00 |
| US social security number | 1.00 | 0.67 |
| **All** | **0.96** | **0.90** |
| All, before column-level scoring | 0.93 | 0.79 |

Read these with care. The test set has 48 column and type pairs, only 3 of them SSNs, so one error moves a score a lot. The values come from the Faker library, but the tables were designed by the author of the rules, and real files are messier. Cell by cell, without column-level scoring, names in the test tables have a recall of 0.62.

```
python benchmark/evaluate.py            # Scores, and errors outside the test set
python benchmark/evaluate.py --check    # Fails if any score drops; runs in CI
python benchmark/evaluate.py --update   # Accepts the current scores as the new baseline
python benchmark/evaluate.py --ner      # Any of the above, with the name model
```

## Limits

- Detection is based on rules, so expect some misses and false alarms. A clean report does not prove that a file has no sensitive data.
- Names are the hardest type. Without a helpful header, only common first names written in Latin letters are recognised.
- Under a vague header such as `name`, any name-like text is reported, with low confidence if it has no common first name.
- In a file without headers, a plausible full date is reported as a possible date of birth with low confidence, unless the column has at least 20 dates and nearly all are from the last 15 years. Birth dates of children in such a file are missed.
- Headers are understood in English only. Column-level scoring makes up for some of this.
- Files with fewer than 20 rows get no column-level scoring.
- In columns that look like IDs, such as `order_id` or `part_no`, values shaped like a card, phone or SSN are reported with low confidence.
- Column headers appear in reports as they are in the file.

## Development

```
python -m pip install -e .
python -m unittest discover -s tests
```

All data in `examples/` and `benchmark/` is made up. Git ignores other CSV files so that real data is not committed by accident.
