# DSPM CSV Scanner

A small data security posture management (DSPM) tool. It scans a CSV file and reports which columns hold sensitive data, how much of it there is, and how serious it is.

It runs locally, needs Python 3.9 or later, and has no other required dependencies. Reports contain masked samples only, never the original values.

## What it finds

| Type | Severity | How it is recognised |
| --- | --- | --- |
| US social security number | Critical | `AAA-GG-SSSS` format, excluding numbers that are never issued. Nine bare digits count under an SSN header, after a label such as "SSN:", or with low confidence when the whole column fits. |
| Credit card number | Critical | Card network prefix, length and Luhn checksum |
| Date of birth | High | A real, plausible date with a header or nearby text such as "DOB" or "born on" |
| Person name | Medium | Column header, or a common first name followed by a surname |
| Email | Medium | Address format |
| Phone number | Medium | International, US and separated local formats. Bare digits count only under a phone header. |

Values inside free text, such as a notes column, are found too.

**Recall comes first.** Sensitive data that is missed stays exposed without anyone knowing, while a false alarm costs a quick look. The scanner therefore reports anything plausible, and uses confidence to separate the likely findings from the doubtful ones. Review low-confidence findings too: SSNs without a helpful header are among them.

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
| `--ner`, `--no-ner` | Require or turn off the name model for free text. Used by default if installed. |

The exit code is 0 when the scan completes, whether or not it finds anything, and 2 on an error.

From Python:

```python
from dspm import scan_csv

result = scan_csv("examples/customers.csv")
for finding in result.findings:
    print(finding.column, finding.data_type.value, finding.confidence.name)
```

To include the name model, pass `name_model=NameModel()` from `dspm.ner`.

## Column-level scoring

A single cell is often ambiguous, so columns with at least 20 values are also judged as a whole:

- **Cards:** a random 16-digit number passes the card checks 3% to 10% of the time. If nearly all values pass, the column holds cards. If few do, the matches are kept with low confidence.
- **SSNs and phones:** about 11% of random SSN-shaped values and 36% of random phone-shaped values fall outside the valid ranges. Part numbers give themselves away like this.
- **Bare SSNs:** a column of nine-digit numbers that all fall in the SSN ranges, and are not sequential, is reported with low confidence. This allows for leading zeros lost in a spreadsheet.
- **Dates of birth:** dates that match the ages of adults are reported even when the header is unclear or in another language.
- **Names:** a column where many values contain a common first name is reported as names, including the uncommon ones.

These rules can lower the confidence of a finding, but never remove it. A header that names the type directly always takes priority. The report says when, and why, a column was judged this way.

## Names in free text (optional)

The rules only know common first names, so they miss most names in sentences. An optional named entity recognition (NER) model, spaCy's `en_core_web_md`, finds many more. It also runs locally:

```
python -m pip install ".[ner]"
python -m spacy download en_core_web_md
```

Once installed, it is used by default. It only reads sentence-like cells in which the rules found no name. Results for names on the held-out data:

| | Rules only | With the model |
| --- | --- | --- |
| Sentences: precision | 1.00 | 0.88 |
| Sentences: recall | 0.25 | 0.89 |
| Sentences: F2 | 0.30 | **0.89** |
| Table columns: precision | 0.93 | 0.79 |
| Table columns: recall | 0.87 | 0.87 |
| Table columns: F2 | **0.88** | 0.85 |

The gain in sentences is much larger than the loss in tables, so it is on by default. In files with no free text it only adds false alarms, so `--no-ner` is the better choice there. It is also slower: 10,000 rows of notes took 6 seconds instead of 0.2. The model is trained on English.

## Detection quality

The benchmark has four parts:

- **Hard cells** (`ground_truth.csv`): 162 hand-written cells picked to be difficult.
- **Sentences** (`text_dev.csv`, `text_test.csv`): 300 each, with names from eight locales and brands and places as traps. The test sentences are held out from tuning.
- **Dev tables:** 8 generated tables for tuning the rules.
- **Test tables:** 22 generated tables with other schemas and languages, held out from tuning, in two sets. The first (`test`) was committed before column-level scoring was written. The second (`test2`), which focuses on SSNs and children's birth dates, was committed before the changes that put recall first.

F2 combines precision and recall, and gives recall more weight.

Results for whole columns on both sets of test tables, with the name model:

| Type | Precision | Recall | F2 |
| --- | --- | --- | --- |
| Person name | 0.79 | 0.87 | 0.85 |
| Email | 1.00 | 1.00 | 1.00 |
| Credit card number | 0.60 | 1.00 | 0.88 |
| Date of birth | 0.73 | 0.89 | 0.85 |
| Phone number | 0.77 | 0.91 | 0.88 |
| US social security number | 0.91 | 1.00 | 0.98 |
| **All findings** | **0.81** | **0.92** | **0.89** |
| Medium and high confidence only | 0.87 | 0.83 | 0.84 |

What the recall-first changes did on these tables:

- **Bare SSNs:** recall for SSNs went from 0.50 to 1.00, with no new false alarms. All of the gain has low confidence.
- **Recent dates in files without headers:** two new false alarms and no new birth dates. It helps on a dev table, and is kept because dropping them silently would hide children's birth dates.

Read these scores with care. The test tables have 72 column and type pairs, only 10 of them SSNs and 3 of them cards, so one error moves a score a lot. The values come from the Faker library, but the tables were designed by the author of the rules, and real files are messier.

```
python benchmark/evaluate.py            # Scores, and errors outside the test set
python benchmark/evaluate.py --check    # Fails if recall or F2 drops; runs in CI
python benchmark/evaluate.py --update   # Accepts the current scores as the new baseline
python benchmark/evaluate.py --ner      # Any of the above, with the name model
```

## Limits

- Detection is based on rules, so expect some misses and false alarms. A clean report does not prove that a file has no sensitive data.
- Names are the hardest type. Without a helpful header or the name model, only common first names written in Latin letters are recognised.
- Under a vague header such as `name`, any name-like text is reported, with low confidence if it has no common first name.
- In a file without headers, every plausible full date is reported as a possible date of birth, with low confidence unless the column matches the ages of adults.
- Birth dates of children are missed under a header the scanner does not understand.
- Headers are understood in English only. Column-level scoring makes up for some of this.
- Files with fewer than 20 rows get no column-level scoring, so bare SSNs without a helpful header are missed there.
- In columns that look like IDs, such as `order_id` or `part_no`, values shaped like a card, phone or SSN are reported with low confidence.
- Column headers appear in reports as they are in the file.

## Development

```
python -m pip install -e .
python -m unittest discover -s tests
```

All data in `examples/` and `benchmark/` is made up. Git ignores other CSV files so that real data is not committed by accident.
