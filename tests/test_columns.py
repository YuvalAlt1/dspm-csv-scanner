import json
import random
import unittest

from dspm.columns import MIN_CELLS, ColumnProfile
from dspm.detectors import Confidence, DataType, card_network, luhn_valid
from dspm.headers import read_header
from dspm.report import to_json, to_text
from dspm.scanner import scan_csv
from test_scanner import TempDirTestCase

NAMES = ["Emily Carter", "Robert Diaz", "Laura Schmidt", "Oluwaseun Ade", "Kevin Moss", "Siobhan Roe"]


def judge(header, values):
    profile = ColumnProfile(read_header(header))
    for row, value in enumerate(values, start=2):
        profile.observe(value, row)
    return profile.verdicts()


def digits(rng, count):
    return "".join(rng.choice("0123456789") for _ in range(count))


def cards(rng, count):
    found = []
    while len(found) < count:
        number = "4" + digits(rng, 15)
        if card_network(number) and luhn_valid(number):
            found.append(number)
    return found


class ColumnProfileTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(7)

    def test_card_checks_across_the_column(self):
        verdict = judge("reference", cards(self.rng, 30))[DataType.CREDIT_CARD]
        self.assertEqual(verdict.confidence, Confidence.HIGH)
        random_numbers = ["4" + digits(self.rng, 15) for _ in range(60)]
        verdict = judge("reference", random_numbers)[DataType.CREDIT_CARD]
        self.assertEqual(verdict.confidence, Confidence.LOW)

    def test_ssn_shaped_part_numbers(self):
        valid = ["{}-45-{}".format(100 + i, 1000 + i) for i in range(60)]
        self.assertEqual(judge("x", valid)[DataType.US_SSN].confidence, Confidence.HIGH)
        mixed = valid + ["900-45-1000", "000-45-1000", "123-00-1000"]
        self.assertEqual(judge("x", mixed)[DataType.US_SSN].confidence, Confidence.LOW)

    def test_bare_ssns_without_a_helpful_header(self):
        ssns = [str(int("{:03}451{:03}".format(1 + i * 12, i))) for i in range(50)]
        self.assertTrue(any(len(s) < 9 for s in ssns))  # Leading zeros are lost
        verdict = judge("c1", ssns)[DataType.US_SSN]
        self.assertEqual((verdict.confidence, verdict.candidate.cells), (Confidence.LOW, 50))
        for other in (
            [digits(self.rng, 9) for _ in range(100)],
            [str(400000000 + i) for i in range(50)],  # Sequential
            [str(10000000 + i * 1234567) for i in range(50)],  # Mostly eight digits
        ):
            self.assertNotIn(DataType.US_SSN, judge("c1", other))

    def test_bare_phone_numbers_without_a_helpful_header(self):
        phones = ["{}55501{:02}".format(210 + i, i) for i in range(30)]
        self.assertEqual(judge("c1", phones)[DataType.PHONE_NUMBER].confidence, Confidence.MEDIUM)
        self.assertEqual(judge("order_id", phones), {})
        sequential = [str(2125550000 + i) for i in range(30)]
        self.assertEqual(judge("c1", sequential), {})

    def test_birth_dates_without_a_helpful_header(self):
        births = ["{}-03-14".format(1945 + i) for i in range(50)]
        self.assertEqual(judge("c1", births)[DataType.DATE_OF_BIRTH].confidence, Confidence.MEDIUM)
        self.assertEqual(judge("date_founded", births), {})
        recent = ["2024-01-{:02}".format(i + 1) for i in range(28)]
        self.assertEqual(judge("", recent)[DataType.DATE_OF_BIRTH].confidence, Confidence.LOW)

    def test_names_without_a_helpful_header(self):
        people = ["{} {}".format(name, chr(65 + i) + "son") for i, name in enumerate(NAMES * 4)]
        self.assertEqual(judge("c1", people)[DataType.PERSON_NAME].confidence, Confidence.HIGH)
        self.assertEqual(judge("product", people), {})
        products = ["Oak Table", "Desk Lamp", "Blue Rug"] * 10
        self.assertEqual(judge("name", products)[DataType.PERSON_NAME].confidence, Confidence.LOW)

    def test_too_few_cells_to_judge(self):
        self.assertEqual(judge("reference", cards(self.rng, MIN_CELLS - 1)), {})

    def test_direct_header_wins(self):
        self.assertEqual(judge("card_number", ["4" + digits(self.rng, 15) for _ in range(60)]), {})


class ColumnScanTests(TempDirTestCase):
    def test_new_finding_covers_the_column_and_stays_masked(self):
        births = ["14/03/{}".format(1945 + i) for i in range(50)]
        result = scan_csv(self.write("id,fecha\n" + "\n".join("1," + b for b in births) + "\n"))
        finding, = result.findings
        self.assertEqual((finding.data_type, finding.cells, finding.first_row), (DataType.DATE_OF_BIRTH, 50, 2))
        self.assertEqual(finding.coverage, 1)
        for report in (to_text(result), to_json(result)):
            self.assertIn("ages of adults", report)
            self.assertNotIn("14/03", report)
        self.assertEqual(json.loads(to_json(result))["findings"][0]["confidence"], "medium")

    def test_recent_dates_without_a_header_are_kept_with_low_confidence(self):
        rows = ["a{}@example.com,2025-01-{:02}".format(i, i + 1) for i in range(28)]
        result = scan_csv(self.write("\n".join(rows) + "\n"))
        self.assertEqual(
            {f.data_type: f.confidence for f in result.findings},
            {DataType.EMAIL: Confidence.HIGH, DataType.DATE_OF_BIRTH: Confidence.LOW},
        )


if __name__ == "__main__":
    unittest.main()
