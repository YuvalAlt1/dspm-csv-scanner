import unittest
from datetime import date, timedelta

from dspm.detectors import Confidence, DataType, detect, parse_date
from dspm.headers import read_header


def types(text, header=""):
    return {m.data_type for m in detect(text, read_header(header))}


class DetectorTestCase(unittest.TestCase):
    def assertFound(self, data_type, cases):
        for text, header in cases:
            with self.subTest(text=text, header=header):
                self.assertEqual(types(text, header), {data_type})

    def assertNothing(self, cases):
        for text, header in cases:
            with self.subTest(text=text, header=header):
                self.assertEqual(types(text, header), set())


class EmailTests(DetectorTestCase):
    def test_found(self):
        self.assertFound(DataType.EMAIL, [
            ("a@example.com", ""),
            ("first.last+tag@mail.example.co.uk", "x"),
            ("Write to <ops@example.com>.", "notes"),
            ("4155550123@example.com", "email"),
        ])

    def test_ignored(self):
        self.assertNothing([("logo@2x.png", "file"), ("@handle", "social"), ("a@b", "x")])


class CreditCardTests(DetectorTestCase):
    def test_networks(self):
        self.assertFound(DataType.CREDIT_CARD, [
            ("4111111111111111", "card_number"),
            ("5555 5555 5555 4444", ""),
            ("2223003122003222", "cc"),
            ("3782-822463-10005", ""),
            ("6011111111111117", "PAN"),
            ("3530111333300000", "payment"),
            ("paid with 4111-1111-1111-1111 today", "notes"),
        ])

    def test_ignored(self):
        self.assertNothing([
            ("4111111111111112", "card_number"),  # Luhn failure
            ("1234567890123456", "order"),
            ("0000000000000000", "card_number"),
            ("9999999999999995", "card_number"),  # Valid Luhn, no such network
            ("ab4111111111111111", "token"),
        ])

    def test_export_formats(self):
        self.assertFound(DataType.CREDIT_CARD, [
            ("4111111111111111.0", "card_number"), ("4111.1111.1111.1111", "card_number"),
        ])

    def test_unseparated_number_in_other_column_is_less_certain(self):
        self.assertEqual(
            detect("4111111111111111", read_header("details"))[0].confidence, Confidence.MEDIUM
        )


class SsnTests(DetectorTestCase):
    def test_found(self):
        self.assertFound(DataType.US_SSN, [
            ("078-05-1120", ""),
            ("078 05 1120", "x"),
            ("078051120", "ssn"),
            ("78051120", "Social Security Number"),  # Leading zero lost in a spreadsheet
            ("SSN is 219-09-9999.", "notes"),
            ("ssn: 219099999", "notes"),
            ("219.09.9999", "ssn"),
        ])

    def test_ignored(self):
        self.assertNothing([
            ("000-12-3456", "ssn"), ("666-12-3456", "ssn"), ("900-12-3456", "ssn"),
            ("123-00-4567", "ssn"), ("123-45-0000", "ssn"),
            ("078051120", "account"),
            ("078051120", "businessName"),  # Contains the letters "ssn"
            ("1-078-05-1120-3", "isbn"),
        ])


class DateOfBirthTests(DetectorTestCase):
    def test_formats(self):
        self.assertFound(DataType.DATE_OF_BIRTH, [
            (text, "date_of_birth") for text in (
                "1990-01-31", "31/01/1990", "01/31/1990", "31.1.90", "Jan 31, 1990",
                "31 January 1990", "31-Jan-90", "19900131", "1990-01-31T00:00:00Z",
                "1990-01-31 00:00:00", "Sept 5 1990",
            )
        ])

    def test_headers(self):
        self.assertFound(DataType.DATE_OF_BIRTH, [
            ("1990-01-31", h) for h in ("DOB", "patientDOB", "birthDate", "Birthday", "Birth Dt")
        ])

    def test_context_in_text(self):
        self.assertFound(DataType.DATE_OF_BIRTH, [
            ("DOB: 01/31/1990", "notes"),
            ("born on 31 January 1990", "notes"),
            ("date of birth is 1990-01-31", "notes"),
        ])

    def test_ignored(self):
        future = (date.today() + timedelta(days=2)).isoformat()
        self.assertNothing([
            ("1990-01-31", "created_at"), ("Renewed 1990-01-31", "notes"),
            (future, "dob"), ("1850-01-01", "dob"), ("1990-02-30", "dob"),
            ("Paris", "birth_place"), ("2024-05-05", "dob_verified"),
        ])

    def test_no_header_is_low_confidence(self):
        self.assertEqual(detect("1990-01-31")[0].confidence, Confidence.LOW)

    def test_two_digit_years_are_in_the_past(self):
        today = date(2026, 6, 1)
        self.assertEqual(parse_date("01/02/26", today).year, 2026)
        self.assertEqual(parse_date("01/02/27", today).year, 1927)


class PhoneTests(DetectorTestCase):
    def test_found(self):
        self.assertFound(DataType.PHONE_NUMBER, [
            ("(212) 555-0143", ""), ("212-555-0143", "x"), ("1-212-555-0143", "x"),
            ("+1 212 555 0143", "x"), ("+972-50-555-0123", "x"), ("+442079460018", "x"),
            ("050-5550123", "x"), ("2125550143", "phone"), ("0505550123", "Mobile"),
            ("212-555-0143 x12", "tel"), ("+375291234567", "msisdn"),
            ("call 212-555-0143 now", "notes"),
        ])

    def test_ignored(self):
        self.assertNothing([
            ("2125550143", "order_id"), ("1990-01-31", "phone"), ("0000000000", "phone"),
            ("1234567890", "phone_id"), ("+40.712776, -74.005974", "coordinates"),
            ("192.168.100.2000", "ip"), ("12345", "phone"), ("112-555-0143", "part"),
        ])


class PersonNameTests(DetectorTestCase):
    def test_found(self):
        self.assertFound(DataType.PERSON_NAME, [
            ("Wojciech", "first_name"), ("O'Brien-Smith", "LastName"), ("Levi, Noa", "Full Name"),
            ("Martin Luther King Jr.", "fullname"), ("נועה לוי", "full_name"),
            ("José García", "customer"), ("Emily Carter", "assigned"),
            ("Spoke with Susan Miller yesterday", "notes"),
            ("Call Susan Miller", "notes"),
        ])

    def test_ignored(self):
        self.assertNothing([
            ("Emily Carter", "product_name"), ("James Street", "notes"),
            ("Acme Corp", "customer"), ("N/A", "first_name"), ("unknown", "full_name"),
            ("emily", "username"), ("emily", "user_name"), ("Daniel", "city"), ("X", "last_name"),
        ])

    def test_ambiguous_header(self):
        header = read_header("name")
        self.assertEqual(detect("Emily Carter", header)[0].confidence, Confidence.MEDIUM)
        self.assertEqual(detect("Blue Widget", header)[0].confidence, Confidence.LOW)


class CellTests(unittest.TestCase):
    def test_identifier_columns_lower_confidence(self):
        for text in ("212-555-0143", "078-05-1120", "4111111111111111"):
            with self.subTest(text=text):
                match, = detect(text, read_header("part_id"))
                self.assertEqual(match.confidence, Confidence.LOW)

    def test_several_types_in_one_cell(self):
        text = (
            "Emily Carter, emily@example.com, 212-555-0143, DOB 1990-01-31, "
            "078-05-1120, 4111 1111 1111 1111"
        )
        matches = detect(text, read_header("notes"))
        self.assertEqual({m.data_type for m in matches}, set(DataType))
        self.assertEqual(len(matches), len(DataType))

    def test_blank(self):
        self.assertEqual(detect(""), [])
        self.assertEqual(detect("   "), [])


if __name__ == "__main__":
    unittest.main()
