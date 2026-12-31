"""Works out what a column header says about the values below it."""

import re
from dataclasses import dataclass
from typing import List

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

# Matched against the header with separators removed: "First_Name" -> "firstname".
_STRONG_NAME = re.compile(
    r"(first|last|full|given|family|middle|maiden)names?|surname|forename|^[fl]name$"
)
_CARD = re.compile(r"(credit|debit|payment|bank)card|card(number|num|no)$|^(card|cc|ccn|pan)$|^cc(number|num|no)$")
_SSN = re.compile(r"socialsecurity|^socsec|^ssn")
_PHONE = re.compile(r"(phone|mobile|telephone|whatsapp)(number|num|no)?\d*$")
_DOB = re.compile(r"dateofbirth|birth(date|day|dt)|^bday$|^bdate$|^dob")

_PHONE_WORDS = {"phone", "telephone", "tel", "mobile", "cell", "cellphone", "ph", "fax", "msisdn", "whatsapp"}
_PERSON_WORDS = {
    "name", "names", "nm", "person", "customer", "client", "contact", "employee", "patient", "owner",
    "manager", "member", "user", "cardholder", "holder", "guest", "student", "passenger",
    "applicant", "beneficiary", "spouse", "author", "recipient", "assignee", "representative",
}
# These make "<word> name" something other than a person's name.
_NOT_PERSON_WORDS = {
    "company", "business", "organization", "organisation", "org", "employer", "vendor", "supplier",
    "product", "item", "brand", "model", "category", "sku", "plan", "service", "campaign",
    "file", "folder", "path", "host", "server", "domain", "device", "app", "application", "table",
    "column", "field", "database", "schema", "project", "team", "department", "group", "role",
    "city", "town", "state", "country", "county", "region", "street", "address", "location",
    "place", "building", "school", "university", "bank", "store", "shop", "hotel", "event", "url",
    "id", "type", "status", "count", "number", "date", "time", "code", "title", "username",
}
# "phone_id" and "dob_verified" describe a phone or a birth date without holding one.
_METADATA_WORDS = {
    "id", "type", "status", "verified", "model", "source", "count", "flag", "created", "updated",
}
# Values here often share the shape of a phone, card or social security number.
_IDENTIFIER_WORDS = {
    "id", "sku", "part", "serial", "version", "order", "invoice", "tracking", "reference", "ref",
    "ip", "isbn", "range", "coordinates", "timestamp", "hash", "uuid",
}
# Dates of something that happened, rather than of a birth.
_EVENT_WORDS = {
    "created", "updated", "modified", "hire", "hired", "start", "end", "joined", "signup", "issued",
    "expiry", "expires", "founded", "published", "released", "opened", "closed", "paid", "shipped",
    "ordered", "death", "deceased",
}


@dataclass(frozen=True)
class HeaderHints:
    """What the header suggests. With no usable header, every flag is False."""

    known: bool = False
    strong_name: bool = False
    weak_name: bool = False
    not_name: bool = False
    card: bool = False
    ssn: bool = False
    phone: bool = False
    dob: bool = False
    identifier: bool = False
    event_date: bool = False


NO_HEADER = HeaderHints()


def split_words(header: str) -> List[str]:
    spaced = _CAMEL_BOUNDARY.sub(" ", header)
    return [word.lower() for word in re.findall(r"[^\W_]+", spaced)]


def read_header(header: str) -> HeaderHints:
    words = split_words(header)
    if not words:
        return NO_HEADER
    word_set = set(words)
    compact = "".join(words)

    strong_name = bool(_STRONG_NAME.search(compact))
    # "user_name" is a login, while "user" on its own may hold a person's name.
    not_name = not strong_name and (
        bool(word_set & _NOT_PERSON_WORDS) or {"user", "name"} <= word_set
    )
    metadata = bool(word_set & _METADATA_WORDS)
    return HeaderHints(
        known=True,
        strong_name=strong_name,
        weak_name=not strong_name and not not_name and bool(word_set & _PERSON_WORDS),
        not_name=not_name,
        card=not metadata and bool(_CARD.search(compact)),
        # Whole words only: "businessname" contains the letters "ssn".
        ssn=not metadata and ("ssn" in word_set or bool(_SSN.search(compact))),
        phone=not metadata
        and (bool(word_set & _PHONE_WORDS) or bool(_PHONE.search(compact))),
        dob=not metadata
        and ("dob" in word_set or "born" in word_set or bool(_DOB.search(compact))),
        identifier=bool(word_set & _IDENTIFIER_WORDS),
        event_date=bool(word_set & _EVENT_WORDS),
    )
