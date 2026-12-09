"""Associate explicitly dated custody and charges in official release text."""

from dataclasses import dataclass
import re

from arrest_records import PERSON_FIELD
from booking_verification import normalized_name

DATE = r"[A-Z][a-z]+ \d{1,2}(?:st|nd|rd|th)?, \d{4}"
AGE = r"(?:,\s*(?:age\s+)?(\d{1,3})(?:\s+years? old)?,|\s+\((\d{1,3})\),?)"
CHARGE = r"[A-Za-z][A-Za-z0-9 ’'()/,-]{2,120}"
CUSTODY = re.compile(
    rf"^(?:UPDATE:\s*)?On (?P<date>{DATE}), (?P<body>.+)$"
)
PASSIVE = re.compile(
    rf"^({PERSON_FIELD}){AGE}\s+was (?:arrested|taken into custody) and (?:was )?charged with ({CHARGE})\.$"
)
NAME_FIRST = re.compile(
    rf"^({PERSON_FIELD}){AGE}\s+was (?:arrested|taken into custody) on ({DATE}) "
    rf"and (?:was )?charged with ({CHARGE})\.$"
)
ACTIVE = re.compile(
    rf"^(?:Austin Police \(APD\) officers|APD officers|officers|deputies|detectives) arrested "
    rf"(?P<name>{PERSON_FIELD}?)(?:(?P<age>{AGE}))?(?:\s+without incident)?"
    rf"(?: and charged (?:him|her|them) with (?P<charge>{CHARGE})\.|\. (?P<charged>.+))$",
    re.I,
)
CHARGED = re.compile(
    rf"^(?P<subject>{PERSON_FIELD}) was charged with (?P<charge>{CHARGE}?)"
    rf"(?: and (?:transported|booked)\b[^.]*)?\.$",
    re.I,
)
WARRANT_CUSTODY = re.compile(
    rf"\b(?:an )?arrest warrant for (?P<charge>{CHARGE}?) was issued on "
    rf"(?P<age>\d{{1,3}})[ -]year[ -]old (?P<name>{PERSON_FIELD})\. "
    rf"On (?P<date>{DATE}),? (?P<subject>{PERSON_FIELD}?) was located [^.]+?"
    rf" and placed under arrest by [^.]+?\.",
    re.I,
)
REPORT = re.compile(r"\b(?:CASE|POLICE REPORT|REPORT)(?:\s+(?:NO\.?|NUMBER))?\s*[:#]\s*(\d{2,4}-\d{3,12})\b", re.I)


@dataclass(frozen=True)
class NewsroomClaim:
    name: str
    age: int | None
    date: str
    charge: str


def case_number(text):
    numbers = set(REPORT.findall(text))
    return next(iter(numbers)) if len(numbers) == 1 else None


def explicit_claims(paragraphs):
    """Accept only confirmed custody and a charge in the same statement."""
    for paragraph in paragraphs:
        text = " ".join(paragraph.split())
        text = re.split(r"\bORIGINAL PRESS (?:RELEASE|REALESE)\b|\bORIGINAL RELEASE\b", text, 1, flags=re.I)[0].strip()
        statement = CUSTODY.fullmatch(text)
        if not statement:
            first = NAME_FIRST.fullmatch(text)
            if first:
                date = re.sub(r"(?<=\d)(?:st|nd|rd|th)(?=,)", "", first[4])
                yield NewsroomClaim(first[1], int(first[2] or first[3]), date, first[5])
                continue
            booked = WARRANT_CUSTODY.search(text)
            if booked and normalized_name(booked["subject"]) in {
                normalized_name(booked["name"]), normalized_name(booked["name"].rsplit(" ", 1)[-1])
            }:
                date = re.sub(r"(?<=\d)(?:st|nd|rd|th)(?=,)", "", booked["date"])
                yield NewsroomClaim(booked["name"], int(booked["age"]), date, booked["charge"])
            continue
        date = re.sub(r"(?<=\d)(?:st|nd|rd|th)(?=,)", "", statement["date"])
        sentence = statement["body"]
        match = PASSIVE.fullmatch(sentence)
        if match:
            yield NewsroomClaim(match[1], int(match[2] or match[3]), date, match[4])
            continue
        match = ACTIVE.fullmatch(sentence)
        if not match or len(match["name"].split()) < 2:
            continue
        name = match["name"]
        charge = match["charge"]
        if not charge:
            subsequent = CHARGED.fullmatch(match["charged"] or "")
            if not subsequent or normalized_name(subsequent["subject"]) not in {
                normalized_name(name), normalized_name(name.rsplit(" ", 1)[-1])
            }:
                continue
            charge = subsequent["charge"]
        age = re.search(r"\d{1,3}", match["age"] or "")
        yield NewsroomClaim(name, int(age[0]) if age else None, date, charge)
