import contextlib
import importlib.util
import io
import unittest
from unittest import mock

from dspm.cli import main
from dspm.detectors import Confidence, DataType, Match, detect
from dspm.headers import read_header
from dspm.ner import BATCH_SIZE, DEFAULT_MODEL, ModelNotInstalled, NameModel, needs_model
from dspm.report import to_json, to_text
from dspm.scanner import scan_csv
from test_scanner import TempDirTestCase

INSTALLED = all(importlib.util.find_spec(name) for name in ("spacy", DEFAULT_MODEL))


class FakeModel:
    """Finds the name "Zorblax" and records what it was asked to read."""

    def __init__(self):
        self.seen = []

    def find(self, texts):
        self.seen += texts
        name = Match(DataType.PERSON_NAME, Confidence.MEDIUM, "Z***")
        return [[name] if "Zorblax" in text else [] for text in texts]


class NeedsModelTests(unittest.TestCase):
    def test_only_sentences_without_a_known_name(self):
        for expected, header, text in (
            (True, "notes", "Forwarded to Zorblax in accounting"),
            (False, "notes", "Spoke with Susan Miller about renewal"),  # Found by the rules
            (False, "notes", "no names here at all"),
            (False, "notes", "Paid 2024-01-01"),
            (False, "company_name", "The Zorblax Trading House"),
            (False, "full_name", "Zorblax Of The North"),
        ):
            with self.subTest(text=text):
                hints = read_header(header)
                self.assertEqual(needs_model(text, hints, detect(text, hints)), expected)


class ScanWithModelTests(TempDirTestCase):
    def test_model_matches_are_added_to_the_findings(self):
        rows = ["Nothing to see here", "Forwarded to Zorblax today", "Call Susan Miller at noon"]
        model = FakeModel()
        result = scan_csv(self.write("notes\n" + "\n".join(rows) + "\n"), name_model=model)
        finding, = result.findings
        self.assertEqual((finding.cells, finding.first_row), (2, 3))
        self.assertEqual(finding.confidence, Confidence.MEDIUM)
        self.assertEqual(model.seen, rows[:2])

    def test_every_batch_is_processed(self):
        count = BATCH_SIZE * 2 + 5
        text = "notes\n" + "Forwarded to Zorblax today\n" * count
        self.assertEqual(scan_csv(self.write(text), name_model=FakeModel()).findings[0].cells, count)

    def test_missing_packages_are_explained(self):
        with mock.patch.dict("sys.modules", {"spacy": None}):
            with self.assertRaisesRegex(ModelNotInstalled, "spacy download"):
                NameModel()
            path = str(self.write("a\n1\n"))
            for option, code, message in (
                (["--ner"], 2, "spacy download"),
                ([], 0, "not installed"),
                (["--no-ner"], 0, ""),
            ):
                with self.subTest(option=option):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        self.assertEqual(main([path] + option), code)
                    self.assertIn(message, err.getvalue())
                    self.assertEqual(bool(message), bool(err.getvalue()))


@unittest.skipUnless(INSTALLED, "needs spaCy and its model")
class RealModelTests(TempDirTestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = NameModel()

    def test_finds_an_uncommon_name_and_masks_it(self):
        text = "Approved by Siobhan Gallagher this morning"
        self.assertEqual(detect(text), [])
        result = scan_csv(self.write("notes\n" + text + "\n"), name_model=self.model)
        self.assertEqual([f.data_type for f in result.findings], [DataType.PERSON_NAME])
        self.assertNotIn("Gallagher", to_text(result) + to_json(result))

    def test_command_line_uses_the_model_by_default(self):
        path = str(self.write("notes\nApproved by Siobhan Gallagher this morning\n"))
        for option, expected in (([], True), (["--no-ner"], False)):
            with self.subTest(option=option):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    main([path] + option)
                self.assertEqual("person_name" in out.getvalue(), expected)

    def test_results_line_up_with_repeated_and_long_texts(self):
        name, plain = "Meeting with Siobhan Gallagher today", "The app crashes on startup"
        found = self.model.find([plain, name, plain, "word " * 5000, name])
        self.assertEqual([bool(m) for m in found], [False, True, False, False, True])


if __name__ == "__main__":
    unittest.main()
