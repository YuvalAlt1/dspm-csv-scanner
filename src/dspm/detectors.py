"""Detectors for the six supported data types.

Each cell is checked by format, then by validity (Luhn, SSN issuing rules, real calendar dates),
then against its column header. A header can confirm a value whose format alone is ambiguous, such
as nine bare digits or a plain date.
"""

import re
from dataclasses import dataclass
from datetime import date
from enum import Enum, IntEnum
from typing import Iterator, List, Optional, Tuple

from .headers import NO_HEADER, HeaderHints
from .names import COMMON_FIRST_NAMES


class DataType(str, Enum):
    PERSON_NAME = "person_name"
    EMAIL = "email"
    CREDIT_CARD = "credit_card"
    DATE_OF_BIRTH = "date_of_birth"
    PHONE_NUMBER = "phone_number"
    US_SSN = "us_ssn"


class Confidence(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass(frozen=True)
class Match:
    data_type: DataType
    confidence: Confidence
    masked: str  # The raw value is deliberately not kept.


Span = Tuple[int, int]
Found = Tuple[Span, Match]


def _digits(text: str) -> str:
    return re.sub(r"[^0-9]", "", text)


def _format_confidence(in_header: bool, distinctive: bool, hints: HeaderHints) -> Confidence:
    """Rates a value that has the right format, using what its column header says."""
    if in_header:
        return Confidence.HIGH
    if hints.identifier:
        return Confidence.LOW  # Probably an ID that happens to have this format.
    return Confidence.HIGH if distinctive else Confidence.MEDIUM


# --- Email ---------------------------------------------------------------------------------------

_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9](?:[A-Za-z0-9._%+'-]{0,63})@(?:[A-Za-z0-9-]{1,63}\.){1,8}([A-Za-z]{2,24})(?![\w-])"
)
_FILE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js"}  # logo@2x.png


def _find_emails(text: str) -> Iterator[Found]:
    if "@" not in text:
        return
    for m in _EMAIL.finditer(text):
        if m.group(1).lower() not in _FILE_EXTENSIONS:
            masked = "{}***@***.{}".format(m.group()[0], m.group(1))
            yield m.span(), Match(DataType.EMAIL, Confidence.HIGH, masked)


# --- Credit card ---------------------------------------------------------------------------------

_CARD = re.compile(r"(?<![\w.+-])[0-9](?:[ .-]?[0-9]){12,18}(?![\w-]|\.[0-9])")
_DECIMAL_EXPORT = re.compile(r"\s*([0-9]{7,19})\.0+\s*")


def luhn_valid(number: str) -> bool:
    total = 0
    for i, char in enumerate(reversed(number)):
        digit = int(char)
        if i % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def card_network(number: str) -> Optional[str]:
    size, two, three, four = len(number), int(number[:2]), int(number[:3]), int(number[:4])
    if number[0] == "4" and size in (13, 16, 19):
        return "visa"
    if size == 16 and (51 <= two <= 55 or 2221 <= four <= 2720):
        return "mastercard"
    if size == 15 and two in (34, 37):
        return "amex"
    if 16 <= size <= 19 and (four == 6011 or two == 65 or 644 <= three <= 649):
        return "discover"
    if 16 <= size <= 19 and 3528 <= four <= 3589:
        return "jcb"
    if 14 <= size <= 19 and (two in (36, 38, 39) or 300 <= three <= 305):
        return "diners"
    if 16 <= size <= 19 and two == 62:
        return "unionpay"
    return None


def _find_cards(text: str, hints: HeaderHints) -> Iterator[Found]:
    for m in _CARD.finditer(text):
        number = _digits(m.group())
        if len(set(number)) == 1 or not card_network(number) or not luhn_valid(number):
            continue
        separated = len(number) != len(m.group())
        if hints.phone and not separated and len(number) <= 15:
            continue  # An international phone number that happens to pass Luhn.
        # About 1 in 10 random digit strings pass Luhn, so an unseparated number in an
        # unrelated column is less certain.
        confidence = _format_confidence(hints.card, separated, hints)
        yield m.span(), Match(DataType.CREDIT_CARD, confidence, "****" + number[-4:])


# --- US social security number -------------------------------------------------------------------

_SSN = re.compile(r"(?<![\w.+-])([0-9]{3})([- ])([0-9]{2})\2([0-9]{4})(?![\w-]|\.[0-9])")


_SSN_DOTTED = re.compile(r"\s*([0-9]{3})\.([0-9]{2})\.([0-9]{4})\s*")
_SSN_IN_TEXT = re.compile(
    r"\b(?:ssn|social\s+security(?:\s+(?:number|no\.?))?)(?:\s+is)?[\s:#=-]{1,4}"
    r"([0-9]{3})([0-9]{2})([0-9]{4})(?![\w-])",
    re.IGNORECASE,
)


SSN_MASK = "***-**-****"


def ssn_valid(area: str, group: str, serial: str) -> bool:
    """Checks the numbers the Social Security Administration never issues."""
    return area not in ("000", "666") and area[0] != "9" and group != "00" and serial != "0000"


def _find_ssns(text: str, hints: HeaderHints) -> Iterator[Found]:
    for m in _SSN.finditer(text):
        if ssn_valid(m.group(1), m.group(3), m.group(4)):
            confidence = _format_confidence(hints.ssn, m.group(2) == "-", hints)
            yield m.span(), Match(DataType.US_SSN, confidence, SSN_MASK)

    for m in _SSN_IN_TEXT.finditer(text):
        if ssn_valid(*m.groups()):
            yield (m.start(1), m.end()), Match(DataType.US_SSN, Confidence.HIGH, SSN_MASK)
    dotted = _SSN_DOTTED.fullmatch(text) if hints.ssn else None
    if dotted and ssn_valid(*dotted.groups()):
        yield (0, len(text)), Match(DataType.US_SSN, Confidence.HIGH, SSN_MASK)

    # Nine bare digits could be anything, so they need an SSN header. Spreadsheets drop leading
    # zeros, which leaves seven or eight digits.
    if hints.ssn and re.fullmatch(r"\s*[0-9]{7,9}\s*", text):
        stripped = text.strip()
        number = stripped.zfill(9)
        if ssn_valid(number[:3], number[3:5], number[5:]):
            confidence = Confidence.HIGH if len(stripped) == 9 else Confidence.MEDIUM
            yield (0, len(text)), Match(DataType.US_SSN, confidence, SSN_MASK)


# --- Dates ---------------------------------------------------------------------------------------

_MONTHS = {
    name: i
    for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)
}
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE_TEXT = (
    r"(?:[0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}"
    r"|[0-9]{1,2}[-/.][0-9]{1,2}[-/.](?:[0-9]{4}|[0-9]{2})"
    r"|[0-9]{1,2}(?:st|nd|rd|th)?[ -]" + _MONTH + r"\.?,?[ -](?:[0-9]{4}|[0-9]{2})"
    r"|" + _MONTH + r"\.?[ -][0-9]{1,2}(?:st|nd|rd|th)?,?[ -][0-9]{4})(?![0-9])"
)
_TIME_TEXT = r"(?:[T ][0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?\s*(?:[AP]M|Z|[+-][0-9]{2}:?[0-9]{2})?)?"
_WHOLE_DATE = re.compile(r"\s*(" + _DATE_TEXT + r")" + _TIME_TEXT + r"\s*", re.IGNORECASE)
_COMPACT_DATE = re.compile(r"\s*((?:19|20)[0-9]{6})\s*")
_DOB_IN_TEXT = re.compile(
    r"\b(?:d\.?o\.?b\.?|date\s+of\s+birth|birth\s?da(?:te|y)|born)(?:\s+is)?(?:\s+on)?[\s:=-]{1,4}("
    + _DATE_TEXT + r")",
    re.IGNORECASE,
)


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(text: str, today: Optional[date] = None) -> Optional[date]:
    """Parses one date. For ambiguous day/month order, any valid reading is accepted."""
    today = today or date.today()
    parts = re.findall(r"[0-9]+|[A-Za-z]{3,}", text)
    if len(parts) == 1 and len(parts[0]) == 8:
        return _safe_date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    if len(parts) != 3:
        return None

    if len(parts[0]) == 4 and parts[0].isdigit():
        return _safe_date(*(int(p) for p in parts))

    year = int(parts[2])
    if len(parts[2]) == 2:
        year += 2000 if year <= today.year % 100 else 1900
    if parts[0].isalpha():
        return _safe_date(year, _MONTHS[parts[0][:3].lower()], int(parts[1]))
    if parts[1].isalpha():
        return _safe_date(year, _MONTHS[parts[1][:3].lower()], int(parts[0]))
    first, second = int(parts[0]), int(parts[1])
    return _safe_date(year, first, second) or _safe_date(year, second, first)


def parse_cell_date(text: str) -> Optional[date]:
    m = _WHOLE_DATE.fullmatch(text) or _COMPACT_DATE.fullmatch(text)
    return parse_date(m.group(1)) if m else None


def _plausible_birth_date(value: Optional[date]) -> bool:
    today = date.today()
    return value is not None and today.year - 120 <= value.year and value <= today


def _find_births(text: str, hints: HeaderHints) -> Iterator[Found]:
    whole = parse_cell_date(text)
    if whole:
        # A plain date is only a date of birth if something says so. With no header at all there
        # is nothing to say either way, so it is reported with low confidence.
        if (hints.dob or not hints.known) and _plausible_birth_date(whole):
            confidence = Confidence.HIGH if hints.dob else Confidence.LOW
            masked = "{}-**-**".format(whole.year)
            yield (0, len(text)), Match(DataType.DATE_OF_BIRTH, confidence, masked)
        return
    for m in _DOB_IN_TEXT.finditer(text):
        value = parse_date(m.group(1))
        if _plausible_birth_date(value):
            masked = "{}-**-**".format(value.year)
            yield m.span(1), Match(DataType.DATE_OF_BIRTH, Confidence.HIGH, masked)


# --- Phone number --------------------------------------------------------------------------------

_EXTENSION = r"(?:\s*(?:x|ext\.?|extension)\s*[0-9]{1,6})?"
_PHONE_INTERNATIONAL = re.compile(
    r"(?<![\w+])\+[1-9](?:[ ().-]{0,2}[0-9]){7,14}(?![0-9])"
    r"(?!\s*,\s*[+-]?[0-9]+\.[0-9])"  # Coordinates
)
_PHONE_US = re.compile(
    r"(?<![\w.+-])(?:1[ .-])?(?:\([2-9][0-9]{2}\)\s?|[2-9][0-9]{2}[ .-])[2-9][0-9]{2}[ .-][0-9]{4}(?![\w-]|\.[0-9])"
)
_PHONE_LOCAL = re.compile(r"(?<![\w.+-])0[0-9]{1,3}[ -][0-9]{3,4}[ -]?[0-9]{3,4}(?![\w-]|\.[0-9])")
_PHONE_CELL = re.compile(r"\s*\+?[0-9(][0-9 ()./-]{5,22}[0-9]" + _EXTENSION + r"\s*", re.IGNORECASE)


def mask_phone(raw: str) -> str:
    return "***" + _digits(raw)[-2:]


def _find_phones(text: str, hints: HeaderHints) -> Iterator[Found]:
    def match(raw: str, confidence: Confidence) -> Match:
        return Match(DataType.PHONE_NUMBER, confidence, mask_phone(raw))

    if hints.phone and _PHONE_CELL.fullmatch(text) and not _WHOLE_DATE.fullmatch(text):
        main = re.split(r"[xe]", text, maxsplit=1, flags=re.IGNORECASE)[0]
        number = _digits(main)
        if 7 <= len(number) <= 15 and len(set(number)) > 1:
            yield (0, len(text)), match(main, Confidence.HIGH)
            return
    in_context = _format_confidence(hints.phone, False, hints)
    for m in _PHONE_INTERNATIONAL.finditer(text):
        yield m.span(), match(m.group(), Confidence.HIGH)
    for pattern in (_PHONE_US, _PHONE_LOCAL):
        for m in pattern.finditer(text):
            yield m.span(), match(m.group(), in_context)


# --- Person name ---------------------------------------------------------------------------------

_NAME_CELL = re.compile(r"[^\W\d_]+(?:[ .,'\u2019-]{1,2}[^\W\d_]+){0,5}\.?")
_NAME_IN_TEXT = re.compile(
    r"\b([A-Z][a-z]+)(?:\s[A-Z]\.?)?\s((?:(?:van|von|de|der|den|del|di|da|la|ben|bin)\s){0,2}(?:Mc|Mac|O['\u2019]|D['\u2019])?[A-Z][a-z]+(?:-[A-Z][a-z]+)?)\b"
)
_NOT_A_NAME = {
    "n/a", "na", "none", "null", "nil", "nan", "unknown", "anonymous", "test", "tbd", "yes", "no",
    "true", "false", "redacted", "deleted", "not available", "not provided", "not applicable",
}
_ORGANIZATION_WORDS = {
    "inc", "ltd", "llc", "llp", "corp", "corporation", "gmbh", "plc", "company", "co", "group",
    "holdings", "bank", "university", "team", "department", "sales", "support", "marketing",
    "finance", "admin", "billing", "legal", "engineering", "operations", "solutions", "systems", "technologies", "services", "foundation",
}
_PLACE_WORDS = {
    "street", "st", "road", "rd", "avenue", "ave", "park", "airport", "hospital", "school",
    "college", "building", "square", "beach", "center", "centre", "bridge", "island", "award",
}


def mask_name(raw: str) -> str:
    return " ".join(word[0] + "***" for word in re.findall(r"[^\W\d_]+", raw))


def _find_names(text: str, hints: HeaderHints) -> Iterator[Found]:
    value = text.strip()
    if (hints.strong_name or hints.weak_name) and _NAME_CELL.fullmatch(value):
        words = [w.lower() for w in re.findall(r"[^\W\d_]+", value)]
        is_name = (
            len("".join(words)) >= 2
            and value.lower() not in _NOT_A_NAME
            and not set(words) & _ORGANIZATION_WORDS
        )
        if is_name:
            if hints.strong_name:
                confidence = Confidence.HIGH
            elif COMMON_FIRST_NAMES.intersection(words):
                confidence = Confidence.MEDIUM
            else:
                confidence = Confidence.LOW  # "name" may also label products or places.
            yield (0, len(text)), Match(DataType.PERSON_NAME, confidence, mask_name(value))
        return

    if hints.not_name:
        return
    m = _NAME_IN_TEXT.search(text)
    while m:
        last = m.group(2).lower()
        is_name = (
            m.group(1).lower() in COMMON_FIRST_NAMES
            and last not in _ORGANIZATION_WORDS | _PLACE_WORDS
        )
        if is_name:
            yield m.span(), Match(DataType.PERSON_NAME, Confidence.MEDIUM, mask_name(m.group()))
        # After "Call Susan" fails, "Susan Miller" must still be tried.
        m = _NAME_IN_TEXT.search(text, m.end() if is_name else m.end(1))


# --- Entry points --------------------------------------------------------------------------------


def detect(text: str, hints: HeaderHints = NO_HEADER) -> List[Match]:
    """Returns every match in one cell.

    The most specific formats run first and claim their characters, so the digits of a card
    number are not also reported as a phone number.
    """
    if not text or text.isspace():
        return []
    exported = _DECIMAL_EXPORT.fullmatch(text)
    if exported:
        text = exported.group(1)  # Some tools export whole numbers as 4111111111111111.0
    claimed = bytearray(len(text))
    matches: List[Match] = []
    for found in (
        _find_emails(text),
        _find_cards(text, hints),
        _find_ssns(text, hints),
        _find_births(text, hints),
        _find_phones(text, hints),
        _find_names(text, hints),
    ):
        for (start, end), match in found:
            if not any(claimed[start:end]):
                claimed[start:end] = b"\x01" * (end - start)
                matches.append(match)
    return matches


def looks_like_data(cell: str) -> bool:
    """True if a first-row cell holds a value, which means the file has no header row."""
    return parse_cell_date(cell) is not None or bool(detect(cell))
