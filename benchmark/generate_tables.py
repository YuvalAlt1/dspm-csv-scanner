"""Generates the labelled tables and sentences.

    python -m pip install -r benchmark/requirements.txt
    python benchmark/generate_tables.py

"dev" tables are for tuning the rules. "test" and "test2" tables are held out: use them to measure
a change, never to choose one. "test2" was added later and focuses on SSNs and children's birth dates. The sets use different schemas, languages, text templates and seeds.
Each NAME.csv has a NAME.labels.csv of the same shape that holds the types in every cell.
"""

import csv
import random
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from faker import Faker

ROWS = 60
TODAY = date(2026, 1, 1)
N, E, C, D, P, S = (
    "person_name", "email", "credit_card", "date_of_birth", "phone_number", "us_ssn"
)


class Maker:
    """Each method returns a function that makes one (value, labels) cell."""

    def __init__(self, seed, locale="en_US"):
        self.fake = Faker(locale)
        self.fake.seed_instance(seed)
        self.rng = random.Random(seed)
        self.serial = self.rng.randint(1000, 90000)

    def plain(self, make):
        return lambda: (str(make()), "")

    def choice(self, *values):
        return lambda: (self.rng.choice(values), "")

    def pattern(self, pattern):
        return self.plain(lambda: "".join(self.rng.choice("0123456789") if c == "#" else c for c in pattern))

    def counter(self):
        def make():
            self.serial += 1
            return self.serial
        return self.plain(make)

    def first(self):
        return lambda: (self.fake.first_name(), N)

    def last(self):
        return lambda: (self.fake.last_name(), N)

    def full(self, style="{f} {l}"):
        return lambda: (style.format(f=self.fake.first_name(), l=self.fake.last_name()), N)

    def email(self):
        return lambda: (self.fake.safe_email(), E)

    def phone(self, *patterns):
        def make():
            text = self.rng.choice(patterns)
            text = text.replace("AAA", str(self.rng.randint(201, 989)))
            return "".join(self.rng.choice("0123456789") if c == "#" else c for c in text), P
        return make

    def card(self, group=0):
        def make():
            number = self.fake.credit_card_number(self.rng.choice(["visa16", "mastercard", "amex"]))
            if group:
                number = " ".join(number[i:i + group] for i in range(0, len(number), group))
            return number, C
        return make

    def ssn(self, bare=False):
        return lambda: (self.fake.ssn().replace("-", "" if bare else "-"), S)

    def ssn_as_number(self):
        """An SSN after a spreadsheet has dropped its leading zeros."""
        return lambda: (str(int(self.fake.ssn().replace("-", ""))), S)

    def day(self, start_age, end_age, style="%Y-%m-%d", label=""):
        def make():
            days = self.rng.randint(int(end_age * 365.25), int(start_age * 365.25))
            return (TODAY - timedelta(days=days)).strftime(style), label
        return make

    def birth(self, style="%Y-%m-%d", oldest=88, youngest=18):
        return self.day(oldest, youngest, style, D)

    def sometimes(self, share, make):
        return lambda: make() if self.rng.random() < share else ("", "")

    def text(self, templates):
        """Fills {name}, {email}, {phone}, {card}, {birth} and {ssn} in a random template."""
        makers = {
            "name": self.full(), "email": self.email(), "phone": self.phone("(AAA) 555-01##", "AAA-555-01##"),
            "card": self.card(4), "birth": self.birth("%m/%d/%Y"), "ssn": self.ssn(),
        }

        def make():
            template = self.rng.choice(templates)
            values, labels = {}, []
            for key, maker in makers.items():
                if "{" + key + "}" in template:
                    values[key], label = maker()
                    labels.append(label)
            return template.format(**values), "|".join(labels)
        return make


def dev_tables():
    m = Maker(101)
    yield "crm", True, {
        "id": m.counter(), "first_name": m.first(), "last_name": m.last(), "email": m.email(),
        "phone": m.phone("(AAA) 555-01##", "AAA55501##"), "birth_date": m.birth(),
        "created_at": m.day(4, 0), "account_owner": m.full(),
        "notes": m.text([
            "Spoke with {name} about renewal", "Send the quote to {email}", "No answer, try again",
            "Call back on {phone}", "{name} asked for an invoice", "Waiting for legal",
        ]),
    }
    m = Maker(102)
    yield "payments", True, {
        "payment_id": m.pattern("4###############"), "card_number": m.card(), "customer": m.full(),
        "reference": m.pattern("################"), "batch": m.pattern("5###############"),
        "amount": m.plain(lambda: m.rng.randint(100, 99999) / 100), "status": m.choice("paid", "failed"),
    }
    m = Maker(103, "es_ES")
    yield "clientes", True, {
        "nombre": m.first(), "apellidos": m.last(), "correo": m.email(),
        "telefono": m.phone("+34 6## ### ###", "+34 9## ### ###"), "fecha_nacimiento": m.birth("%d/%m/%Y"),
        "ciudad": m.plain(m.fake.city), "fecha_alta": m.day(5, 0, "%d/%m/%Y"),
    }
    m = Maker(104)
    yield "no_header", False, {
        "a": m.full(), "b": m.email(), "c": m.birth(), "d": m.day(3, 0), "e": m.phone("AAA55501##"),
    }
    m = Maker(105)
    products = ["Oak Table", "Desk Lamp", "Blue Rug", "Wall Clock", "Steel Shelf", "Office Chair", "Glass Vase"]
    yield "inventory", True, {
        "sku": m.pattern("###-###-####"), "part": m.pattern("###-##-####"), "name": m.choice(*products),
        "supplier": m.plain(m.fake.company), "made_on": m.day(3, 0),
        "price": m.plain(lambda: m.rng.randint(100, 90000) / 100), "bin": m.pattern("##########"),
    }
    m = Maker(106)
    yield "opaque_headers", True, {
        "c1": m.full(), "c2": m.birth("%m/%d/%Y"), "c3": m.card(), "c4": m.ssn(),
        "c5": m.phone("AAA55501##"), "c6": m.day(6, 0, "%m/%d/%Y"), "c7": m.pattern("################"),
        "c8": m.pattern("###-##-####"),
    }
    m = Maker(107)
    yield "nine_digits", True, {
        "c1": m.ssn(bare=True), "c2": m.pattern("#########"), "c3": m.plain(lambda: 400000000 + m.rng.randint(0, 5000)),
        "c4": m.ssn_as_number(), "c5": m.pattern("########"),
    }
    m = Maker(108)
    yield "class_list", False, {"a": m.full(), "b": m.birth(oldest=11, youngest=5), "c": m.day(2, 0)}


def test_tables():
    m = Maker(9001)
    yield "contacts", True, {
        "ContactId": m.plain(lambda: m.fake.bothify("003??########")), "Salutation": m.choice("Mr.", "Ms.", "Dr."),
        "FirstName": m.first(), "LastName": m.last(), "Title": m.plain(m.fake.job), "Email": m.email(),
        "MobilePhone": m.phone("AAA.555.01##", "+1 AAA 555 01##"), "Birthdate": m.birth(),
        "MailingCity": m.plain(m.fake.city), "LeadSource": m.choice("Web", "Referral", "Partner"),
        "LastModifiedDate": m.day(2, 0, "%Y-%m-%dT%H:%M:%SZ"), "ReportsTo": m.full(),
    }
    m = Maker(9002)
    yield "shop_orders", True, {
        "Order": m.counter(), "Paid at": m.day(1, 0, "%Y-%m-%d %H:%M:%S"), "Billing Name": m.full(),
        "Billing Phone": m.phone("AAA55501##"), "Shipping City": m.plain(m.fake.city), "Email": m.email(),
        "Lineitem name": m.choice("Canvas Tote", "Wool Socks", "Rose Candle", "Jack Plane", "Amber Soap"),
        "Lineitem sku": m.pattern("###-###-####"), "Payment Reference": m.pattern("4###############"),
        "Vendor": m.plain(m.fake.company),
        "Notes": m.sometimes(0.5, m.text([
            "Gift for {name}", "Leave with the doorman", "Ring {phone} on arrival", "Please hurry, thanks!",
        ])),
    }
    m = Maker(9003)
    yield "patients", True, {
        "Id": m.plain(m.fake.uuid4), "BIRTHDATE": m.birth(oldest=96, youngest=0),
        "DEATHDATE": m.sometimes(0.2, m.day(15, 0)), "SSN": m.ssn(), "DRIVERS": m.pattern("S########"),
        "PASSPORT": m.pattern("X########X"), "FIRST": m.first(), "LAST": m.last(),
        "MARITAL": m.choice("M", "S", "D"), "BIRTHPLACE": m.plain(m.fake.city), "ZIP": m.pattern("#####"),
    }
    m = Maker(9004)
    yield "address_book", True, {
        "Name": m.full(), "Given Name": m.first(), "Family Name": m.last(), "Group Membership": m.choice("Friends", "Work"),
        "Birthday": m.sometimes(0.6, m.birth()), "E-mail 1 - Value": m.email(),
        "Phone 1 - Type": m.choice("Mobile", "Home"), "Phone 1 - Value": m.phone("AAA-555-01##", "+44 7700 900###"),
        "Organization 1 - Name": m.plain(m.fake.company),
    }
    m = Maker(9005, "de_DE")
    yield "kunden", True, {
        "Kundennummer": m.counter(), "Vorname": m.first(), "Nachname": m.last(), "Geburtsdatum": m.birth("%d.%m.%Y"),
        "Telefon": m.phone("+49 30 23125 ###", "0171 39200##"), "Ort": m.plain(m.fake.city),
        "Eintrittsdatum": m.day(12, 0, "%d.%m.%Y"), "E-Mail": m.email(),
    }
    m = Maker(9006)
    yield "staff", True, {
        "emp_no": m.pattern("#########"), "emp_nm": m.full("{l}, {f}"), "mgr": m.full(), "natl_id": m.ssn(bare=True),
        "dt_brth": m.birth("%Y%m%d", 66, 19), "work_ph": m.phone("AAA-555-01##"), "hire_dt": m.day(30, 0, "%Y%m%d"),
        "dept": m.choice("Sales", "Finance", "Legal"), "corp_card": m.sometimes(0.4, m.card()),
    }
    m = Maker(9007)
    yield "tickets", True, {
        "ticket": m.counter(), "requester": m.full(), "opened": m.day(1, 0, "%Y-%m-%d %H:%M"),
        "subject": m.choice("Cannot log in", "Refund request", "Delivery is late", "Change my plan"),
        "body": m.text([
            "Hi, this is {name}. My card {card} was charged twice.", "You can reach me at {phone} or {email}.",
            "I was born on {birth} and need to verify my account.", "The app crashes when I open settings.",
            "Regards, {name}", "My social is {ssn}, please update the file.", "Order 7731902 never arrived.",
            "Thanks for the help Friday!", "Please add my wife {name} to the policy.",
        ]),
        "assignee": m.full(),
    }
    m = Maker(9008)
    yield "library", True, {
        "isbn13": m.pattern("978##########"), "title": m.plain(lambda: m.fake.catch_phrase().title()), "author": m.full(),
        "publisher": m.plain(m.fake.company), "published": m.day(70, 1), "copies": m.plain(lambda: m.rng.randint(1, 9)),
    }
    m = Maker(9009)
    yield "card_log", False, {
        "a": m.day(1, 0, "%Y-%m-%d %H:%M:%S"), "b": m.pattern("##########"), "c": m.card(),
        "d": m.plain(lambda: m.rng.randint(100, 99999) / 100), "e": m.plain(m.fake.company),
    }
    m = Maker(9010)
    yield "web_log", True, {
        "ip": m.plain(m.fake.ipv4), "ts": m.pattern("17########"), "session": m.pattern("################"),
        "path": m.plain(m.fake.uri_path), "agent": m.plain(m.fake.user_agent), "bytes": m.pattern("#####"),
        "trace": m.pattern("###################"),
    }
    m = Maker(9011, "fr_FR")
    yield "abonnes", True, {
        "nom": m.last(), "prenom": m.first(), "date_naissance": m.birth("%d/%m/%Y"),
        "tel_portable": m.phone("06 39 98 ## ##", "+33 6 39 98 ## ##"), "ville": m.plain(m.fake.city),
        "date_inscription": m.day(6, 0, "%d/%m/%Y"), "courriel": m.email(),
    }
    m = Maker(9012)
    yield "assets", True, {
        "asset": m.pattern("###-##-####"), "model": m.choice("Vera 200", "Atlas 9", "Marina X"),
        "commissioned": m.day(45, 0), "site": m.plain(m.fake.city), "custodian": m.full(),
        "meter": m.pattern("##########"), "next_service": m.day(0, -2),
    }


def test2_tables():
    m = Maker(9101)
    yield "benefits", True, {
        "member": m.full(), "mbr_tin": m.ssn(bare=True), "plan_cd": m.choice("HMO1", "PPO2", "HSA3"),
        "elig_dt": m.day(9, 0), "premium": m.plain(lambda: m.rng.randint(90, 900)),
    }
    m = Maker(9102)
    yield "tax_forms", True, {
        "recipient": m.full(), "recipient_tin": m.ssn(), "payer_tin": m.pattern("##-#######"),
        "box1": m.plain(lambda: m.rng.randint(600, 90000)), "tax_year": m.choice("2023", "2024"),
    }
    m = Maker(9103)
    yield "hr_no_header", False, {
        "a": m.full("{l}, {f}"), "b": m.ssn(bare=True), "c": m.day(20, 0), "d": m.pattern("#####"),
    }
    m = Maker(9104, "en_GB")
    yield "school_no_header", False, {
        "a": m.full(), "b": m.birth("%d/%m/%Y", 17, 5), "c": m.choice("Year 3", "Year 7", "Year 11"),
        "d": m.phone("07700 900###"), "e": m.day(6, 0, "%d/%m/%Y"),
    }
    m = Maker(9105)
    yield "payroll", True, {
        "col_a": m.ssn_as_number(), "col_b": m.pattern("#########"),
        "col_c": m.choice("021000021", "011401533", "091000019"), "col_d": m.plain(lambda: m.rng.randint(900, 9000)),
    }
    m = Maker(9106)
    yield "loans", True, {
        "loan_no": m.plain(lambda: 730010000 + m.rng.randint(0, 9000)), "borrower": m.full(),
        "co_borrower": m.sometimes(0.5, m.full()), "taxpayer_id": m.ssn(), "phone_1": m.phone("AAA55501##"),
        "opened": m.day(12, 0),
    }
    m = Maker(9107)
    yield "claims", True, {
        "claim": m.pattern("#########"), "subscriber": m.ssn(bare=True), "patient": m.full(), "svc_date": m.day(3, 0),
        "narrative": m.text([
            "Patient seen by {name} after a fall", "Knee pain for two weeks", "Referred by Dr. {name}",
            "X-ray was clear, no follow-up", "{name} (mother) gave consent", "Sent results to {email}",
        ]),
    }
    m = Maker(9108)
    yield "warehouse", True, {
        "lot": m.pattern("#########"), "zip4": m.pattern("#####-####"), "counted_on": m.day(2, 0),
        "bay": m.pattern("########"), "qty": m.plain(lambda: m.rng.randint(1, 500)),
    }
    m = Maker(9109)
    yield "clinic", True, {
        "pt_name": m.full(), "bd": m.birth("%m/%d/%Y", 16, 0), "visit": m.day(1, 0, "%m/%d/%Y"),
        "guardian_email": m.email(), "weight_kg": m.plain(lambda: m.rng.randint(4, 70)),
    }
    m = Maker(9110)
    yield "workers", True, {
        "worker": m.full(), "soc_sec_no": m.ssn(bare=True), "vendor_no": m.pattern("#########"),
        "ein": m.pattern("##-#######"), "agency": m.plain(m.fake.company), "cell": m.phone("AAA55501##"),
        "last_worked": m.day(4, 0),
    }


# {n} is a full name, {f} a first name. The other sentences name brands, places and products.
DEV_TEXT = [
    "Spoke with {n} about the renewal.", "{n} asked us to call back on Monday", "Meeting moved, {n} is on leave",
    "Forwarded to {n} in accounting", "Contract signed by {n} and {n}", "{f} said the parcel never came",
    "Thanks, {n}", "Customer's husband, {n}, will collect the order", "per {n}: ok to refund",
    "Please remove {n} from the account", "Escalated by {f} after the second call",
    "Shipment left Santa Barbara on Tuesday", "Customer compared us with Morgan Stanley",
    "Replaced the Martin guitar strings", "Prefers delivery to the Austin office", "Asked about the Tesla Model 3",
    "Paid through Wells Fargo", "Interested in the Jordan sneakers", "Call back after Easter",
    "Moved from Florence to Milan", "Wants the Victoria sofa in grey", "Please check with Legal", "No answer",
]
TEST_TEXT = [
    "I talked to {n} yesterday and nothing happened", "This is {n}, I still have no invoice",
    "{n} (wife) is also on the policy", "Technician {n} arrived two hours late", "Hi {f}, can you look at this?",
    "Complaint from {n} regarding noise", "Refund approved - {n}", "Kind regards {n}",
    "The driver was rude. His name is {n}.", "Interview with {n} went well", "cc {n}, {n}",
    "Lost my badge, {f} let me in", "Dr. {n} confirmed the appointment", "{n} no longer works here",
    "Booked a table at Charlotte Street Hotel", "Our flight to San Jose was cancelled",
    "The Dyson vacuum stopped working", "I bought it at Marks and Spencer", "Johnson & Johnson recalled the batch",
    "The Paris store was closed", "Got a Kenwood mixer as a gift", "Is the Lincoln branch open on Sunday?",
    "Mercedes dealership quoted less", "App crashes on Windows 11", "Please update my address", "Great service!",
    "Visited the St. Louis warehouse", "Can I pay with American Express?",
]
TEXT_LOCALES = ["en_US", "en_GB", "en_IN", "en_NG", "es_MX", "pl_PL", "tr_TR", "it_IT"]


def write_text(path, templates, seed, rows=300):
    rng = random.Random(seed)
    people = [Maker(seed + i, locale) for i, locale in enumerate(TEXT_LOCALES)]
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["header", "value", "expected", "note"])
        for _ in range(rows):
            text = template = rng.choice(templates)
            while "{" in text:
                person = rng.choice(people)
                full = "{} {}".format(person.fake.first_name(), person.fake.last_name())
                text = text.replace("{n}", full, 1) if "{n}" in text else text.replace("{f}", full.split()[0], 1)
            writer.writerow(["notes", text, N if "{" in template else "", ""])


def write(folder, name, has_header, columns):
    rows = [[make() for make in columns.values()] for _ in range(ROWS)]
    for part, suffix in enumerate((".csv", ".labels.csv")):
        with (folder / (name + suffix)).open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            if has_header or part == 1:
                writer.writerow(columns)
            writer.writerows([cell[part] for cell in row] for row in rows)


if __name__ == "__main__":
    for split, tables in (("dev", dev_tables), ("test", test_tables), ("test2", test2_tables)):
        folder = Path(__file__).parent / "tables" / split
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        for name, has_header, columns in tables():
            write(folder, name, has_header, columns)
    write_text(Path(__file__).parent / "text_dev.csv", DEV_TEXT, 201)
    write_text(Path(__file__).parent / "text_test.csv", TEST_TEXT, 9201)
