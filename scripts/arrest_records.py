"""Normalize explicit arrest fields before checking adult or photo evidence."""

import re

from booking_verification import normalized_name, verified_booking

FIELD = re.compile(
    r"(?im)(?:^|(?<=[.;])[ \t]*)(?:[ \t]*)(?P<role>"
    r"PERSON ARRESTED|ARRESTED PERSON|ARRESTEE|ARRESTED|"
    r"SUSPECT|VICTIM|WITNESS|REPORTING PARTY|COMPLAINANT|CHARGES?|WARRANT)(?:[ \t]*:|[ \t]+[-–—][ \t]+)"
)
ARREST_ROLES = {"ARRESTED", "ARRESTEE", "PERSON ARRESTED", "ARRESTED PERSON"}
PERSON = r"[^\W\d_]+(?:[’'.-][^\W\d_]+)*\.?"
PERSON_FIELD = rf"{PERSON}(?:[ \t]+{PERSON}){{0,8}}"
NAME = re.compile(rf"({PERSON_FIELD})(?:\s*,\s*({PERSON_FIELD}))?")
NON_NAME = re.compile(
    r"\b(?:ADULT|UNKNOWN|UNNAMED|UNDISCLOSED|WITHHELD|SUBJECT|SUSPECT|PERSON|VICTIM|WITNESS|"
    r"PARTY|WARRANT|CHARGE[DS]?|DRIVING|INTOXICATED|JUVENILE|MALE|FEMALE|NO ARREST|"
    r"THEFT|HARASSMENT|ASSAULT|BURGLARY|DWI|POSSESSION|FRAUD|DISORDERLY|MISCHIEF)\b", re.I
)
AGE = re.compile(r"(?:[,; (]+|^)(?:AGE\s*:?\s*(\d{1,3})|(\d{1,3})\s+YEARS? OLD)\)?$", re.I)
NEGATED = re.compile(r"^(?:NO ARREST|NOT ARRESTED|NONE\b|NO ONE\b|N/?A\b)", re.I)
CUSTODY = re.compile(
    r"\b(?:was|were)\s+(?:placed under arrest|taken into custody|arrested)\b", re.I
)
UNCERTAIN = re.compile(
    r"\b(?:if|whether|possibly|may|might|would|could|expected|reported to have|believed|"
    r"no (?:one|suspects?|subjects?|persons?|individuals?)|nobody|not|never|denied|said|stated|claimed|alleged)\b|\?",
    re.I,
)


def read_arrest_fields(body):
    """Return one private record per explicit arrest field, including unnamed arrests."""
    fields = list(FIELD.finditer(body))
    arrests = []
    current = None
    for index, marker in enumerate(fields):
        end = fields[index + 1].start() if index + 1 < len(fields) else len(body)
        section = " ".join(body[marker.end():end].split())
        role = marker["role"].upper()
        if role not in ARREST_ROLES:
            if role in {"CHARGE", "CHARGES", "WARRANT"}:
                if current is not None and section:
                    current["charge_line"] = " ".join(
                        part for part in (current["charge_line"], f"{role}: {section}") if part
                    )
            else:
                current = None
            continue
        current = None
        if NEGATED.match(section):
            continue
        subject, separator, reason = section.partition(":")
        # AGE is a labeled continuation of the subject field, not a charge.
        if separator and subject.upper().rstrip().endswith(" AGE"):
            age, second, rest = reason.partition(":")
            if re.fullmatch(r"\s*\d{1,3}[) ]*", age):
                subject, reason = subject + ": " + age, rest if second else ""
        age = AGE.search(subject)
        if age:
            subject = subject[:age.start()].strip()
        match = NAME.fullmatch(subject) if not NON_NAME.search(subject) else None
        name = None
        if match and (match[2] or len(match[1].split()) > 1):
            name = " ".join(part for part in (match[2], match[1]) if part)
            if name.isupper():
                name = name.title()
        elif not name:
            reason = section
        reason = re.sub(r":\s*\d+\s+[^:]+[.]?\s*$", "", reason).strip().rstrip(".")
        current = dict(name=name, age=int(age[1] or age[2]) if name and age else None, charge_line=reason)
        arrests.append(current)
    if not arrests:
        for sentence in re.split(r"[.;\n]", body):
            if CUSTODY.search(sentence) and not UNCERTAIN.search(sentence):
                # Prose can establish that an arrest occurred. It never identifies an arrestee here.
                arrests.append(dict(name=None, age=None, charge_line=sentence.strip()))
                break
    return arrests


def adult_booking(arrest, evidence):
    """Return a display name and reviewed record for this person, independently of photos."""
    name, age = arrest["name"], arrest.get("age")
    if not name or age is not None and not 17 <= age <= 120:
        return None, None
    if any(row.get("rejected") and not row.get("arrested_name") for row in evidence):
        return None, None
    matches = [
        row for row in evidence if isinstance(row.get("arrested_name"), str)
        and normalized_name(row["arrested_name"]) == normalized_name(name)
    ]
    if matches:
        booking = verified_booking(matches, name)
        if age == 17 and booking and not (
            booking.get("texas_adult_proceeding_confirmed") is True
            and booking.get("age17_editorial_approved") is True
        ):
            return None, None
        return (" ".join(booking["arrested_name"].split()), booking) if booking else (None, None)
    if age is not None and age >= 18:
        return name, None
    return None, None
