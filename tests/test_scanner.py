import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from dspm.cli import main
from dspm.detectors import Confidence, DataType
from dspm.report import to_json, to_text
from dspm.scanner import ScanError, scan_csv

EXAMPLE = Path(__file__).parent.parent / "examples" / "customers.csv"


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def write(self, text, encoding="utf-8"):
        path = self.dir / "data.csv"
        path.write_bytes(text.encode(encoding))
        return path


def found(result):
    return {(f.column, f.data_type) for f in result.findings}


class ScannerTests(TempDirTestCase):
    def test_example_file(self):
        result = scan_csv(EXAMPLE)
        self.assertEqual((result.rows, result.columns, result.severity), (5, 10, "critical"))
        self.assertEqual(found(result), {
            ("full_name", DataType.PERSON_NAME),
            ("email", DataType.EMAIL),
            ("phone", DataType.PHONE_NUMBER),
            ("date_of_birth", DataType.DATE_OF_BIRTH),
            ("ssn", DataType.US_SSN),
            ("card_number", DataType.CREDIT_CARD),
            ("notes", DataType.EMAIL),
            ("notes", DataType.PERSON_NAME),
            ("notes", DataType.DATE_OF_BIRTH),
        })

    def test_counts_and_rows(self):
        result = scan_csv(self.write("id,email\n1,\n\n2,a@example.com\n3,none\n"))
        finding, = result.findings
        self.assertEqual((finding.cells, finding.non_empty_cells, finding.first_row), (1, 2, 4))
        self.assertEqual(finding.coverage, 0.5)

    def test_no_header_is_detected(self):
        result = scan_csv(self.write("Emily,a@example.com\nDan,b@example.com\n"))
        self.assertFalse(result.has_header)
        self.assertEqual(result.rows, 2)
        self.assertEqual(found(result), {("column_2", DataType.EMAIL)})

    def test_header_override(self):
        result = scan_csv(self.write("x,y\n1,2\n"), has_header=False)
        self.assertEqual(result.rows, 2)

    def test_duplicate_columns_stay_separate(self):
        result = scan_csv(self.write("email,email\na@example.com,b@example.com\n"))
        self.assertEqual([f.column_index for f in result.findings], [1, 2])

    def test_row_longer_than_header(self):
        result = scan_csv(self.write("id,x\n1,2,a@example.com\n"))
        self.assertEqual(found(result), {("column_3", DataType.EMAIL)})

    def test_delimiters(self):
        for delimiter in ",;\t|":
            with self.subTest(delimiter=delimiter):
                text = "id,email,note\n1,a@example.com,x\n2,b@example.com,y\n"
                result = scan_csv(self.write(text.replace(",", delimiter)))
                self.assertEqual(result.columns, 3)
                self.assertEqual(found(result), {("email", DataType.EMAIL)})

    def test_encodings(self):
        text = "full_name,email\nJosé,a@example.com\n"
        expected = {("full_name", DataType.PERSON_NAME), ("email", DataType.EMAIL)}
        for encoding, option in (("utf-8-sig", None), ("utf-16", None), ("cp1252", "cp1252")):
            with self.subTest(encoding=encoding):
                self.assertEqual(found(scan_csv(self.write(text, encoding), encoding=option)), expected)

    def test_errors(self):
        with self.assertRaisesRegex(ScanError, "--encoding"):
            scan_csv(self.write("full_name\nJosé\n", "cp1252"))
        with self.assertRaisesRegex(ScanError, "Cannot read"):
            scan_csv(self.dir / "missing.csv")
        with self.assertRaisesRegex(ScanError, "Unknown encoding"):
            scan_csv(self.write("a\n"), encoding="nope")

    def test_empty_and_clean_files(self):
        for text in ("", "\n\n", "id,total\n1,20\n"):
            with self.subTest(text=text):
                result = scan_csv(self.write(text))
                self.assertEqual((result.findings, result.severity), ([], "none"))

    def test_large_field(self):
        result = scan_csv(self.write('id,blob\n1,"{} a@example.com"\n'.format("x " * 100000)))
        self.assertEqual(found(result), {("blob", DataType.EMAIL)})

    def test_few_certain_cells_do_not_raise_confidence(self):
        names = ["Blue Widget"] * 20 + ["Emily Carter"]
        result = scan_csv(self.write("name\n" + "\n".join(names) + "\n"))
        self.assertEqual(result.findings[0].confidence, Confidence.LOW)


class ReportTests(TempDirTestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_reports_never_contain_raw_values(self):
        result = scan_csv(EXAMPLE)
        reports = to_text(result) + to_json(result)
        sensitive = ("full_name", "email", "phone", "date_of_birth", "ssn", "card_number")
        with EXAMPLE.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                for column in sensitive:
                    if row[column]:
                        self.assertNotIn(row[column], reports)
        for value in ("Susan", "Miller", "levi.home", "1969-12-30"):  # From the notes column
            self.assertNotIn(value, reports)

    def test_control_characters_in_headers_are_not_printed(self):
        result = scan_csv(self.write('"e\x1b[2Jmail\nx"\na@example.com\n'))
        self.assertEqual(len(result.findings), 1)
        self.assertNotIn("\x1b", to_text(result))
        self.assertEqual(len(to_text(result).splitlines()), 6)

    def test_json_output(self):
        code, out, _ = self.run_cli(EXAMPLE, "--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["severity"], "critical")

    def test_output_file(self):
        target = self.dir / "report.json"
        code, out, _ = self.run_cli(EXAMPLE, "-f", "json", "-o", target)
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["rows"], 5)

    def test_refuses_to_overwrite_the_input(self):
        path = self.write("email\na@example.com\n")
        code, _, err = self.run_cli(path, "-o", path)
        self.assertEqual(code, 2)
        self.assertIn("overwrite", err)
        self.assertIn("a@example.com", path.read_text())

    def test_missing_file(self):
        code, _, err = self.run_cli(self.dir / "missing.csv")
        self.assertEqual(code, 2)
        self.assertIn("Cannot read", err)


if __name__ == "__main__":
    unittest.main()
