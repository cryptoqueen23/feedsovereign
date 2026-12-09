"""Extract adult arrests from supported official newsroom formats."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

from arrest_records import adult_booking
from booking_photos import photo_reference
from booking_verification import normalized_name
from newsroom_claims import case_number, explicit_claims
from regional_sources import AUSTIN, AUSTIN_NEWS, KILLEEN, KILLEEN_RSS, ROUND_ROCK, ROUND_ROCK_NEWS

TRAVIS = "Travis County Sheriff's Office"
TRAVIS_HOME = "https://www.tcsheriff.org"
TRAVIS_NEWS = "/about/media/press-releases/"
DATE = r"[A-Z][a-z]+ \d{1,2}, \d{4}"
NAME = r"[A-Z][A-Za-z'’-]+(?: [A-Z][A-Za-z'’-]+){1,5}"
CHARGE = r"[A-Z][A-Za-z /'’()-]{2,80}"
CENTRAL = ZoneInfo("America/Chicago")


def read_travis_release(soup):
    body = soup.select_one("main [itemprop=articleBody]")
    if body is None:
        return
    paragraphs = [p.get_text(" ", strip=True) for p in body.select("p")]
    release = next((re.fullmatch(rf"FOR IMMEDIATE RELEASE: ({DATE})", p)
                    for p in paragraphs if p.startswith("FOR IMMEDIATE RELEASE:")), None)
    if not release:
        return
    published = datetime.strptime(release[1], "%B %d, %Y").replace(tzinfo=CENTRAL)
    for context, statement in zip(paragraphs, paragraphs[1:]):
        dates = set(re.findall(DATE, context))
        if len(dates) != 1 or not re.search(r"\b[Dd]eputies responded\b", context):
            continue
        match = re.fullmatch(
            rf"Suspect ({NAME}), (\d{{2,3}}), of [A-Za-z .'-]+, "
            rf"was arrested on scene and is charged with ({CHARGE})\.",
            statement,
        )
        if match:
            name, _ = adult_booking({"name": match[1], "age": int(match[2])}, [])
            if name:
                yield name, dates.pop(), match[3], published, TRAVIS


    # Explicit standalone arrest statements also establish custody and date.
    for statement in paragraphs:
        match = re.fullmatch(
            rf"On ({DATE}), ({NAME}), (?:age )?(\d{{2,3}}), "
            rf"was arrested and charged with ({CHARGE})\.", statement
        )
        if match:
            name, _ = adult_booking({"name": match[2], "age": int(match[3])}, [])
            if name:
                yield name, match[1], match[4], published, TRAVIS


def read_austin_release(soup, published):
    body = soup.select_one("article .coh-wysiwyg")
    if body is None:
        return
    subjects = {}
    for field in body.select("strong"):
        if field.get_text(strip=True) != "Suspect (Arrested):":
            continue
        text = " ".join(field.parent.get_text(" ", strip=True).removeprefix("Suspect (Arrested):").split())
        match = re.fullmatch(rf"({NAME}), [^,\d]+, (\d{{2,3}}) years old", text)
        if not match or match[1] in subjects:
            return
        subjects[match[1]] = int(match[2])
    if not subjects:
        return

    text = " ".join(body.get_text(" ", strip=True).split())
    # Ignore prior versions appended below an update.
    text = re.split(r"ORIGINAL PRESS (?:RELEASE|REALESE)", text, maxsplit=1, flags=re.I)[0]
    warrant = re.search(
        rf"arrest warrants were issued for ({NAME}) and ({NAME}) on charges of ({CHARGE})\.", text
    )
    if not warrant or not {warrant[1], warrant[2]} <= subjects.keys():
        return
    surnames = {person: person.rsplit(" ", 1)[-1] for person in subjects}
    first = re.search(
        rf"On ({DATE}), [^.]+? located ([A-Z][A-Za-z'’-]+) [^.]+? and took him into custody on the warrant\. "
        rf"That same day, the task force located ([A-Z][A-Za-z'’-]+) [^.]+? and took him into custody for the warrant\.",
        text,
    )
    if not first or {first[2], first[3]} != {surnames[warrant[1]], surnames[warrant[2]]}:
        return
    for person in (warrant[1], warrant[2]):
        name, _ = adult_booking({"name": person, "age": subjects[person]}, [])
        if name and list(surnames.values()).count(surnames[person]) == 1:
            yield name, first[1], warrant[3], published, "United States Marshals Service Lone Star Fugitive Task Force"


def read_page(url):
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    if response.url != url or len(response.content) > 3_000_000:
        raise ValueError("Unexpected newsroom response")
    return BeautifulSoup(response.content, "html.parser")


def travis_candidates(now):
    url = urljoin(TRAVIS_HOME, f"{TRAVIS_NEWS}{now.astimezone(CENTRAL).year}-press-releases")
    try:
        soup = read_page(url)
    except (requests.RequestException, ValueError) as exc:
        print("Travis County press releases unavailable:", type(exc).__name__)
        return []
    candidates = []
    for anchor in soup.select("main .list-title a[href]")[:6]:
        target = urljoin(url, anchor["href"])
        if target.startswith(url + "/"):
            candidates.append((target, None, TRAVIS, "Travis County"))
    return candidates


def extract_candidate(candidate):
    url, published, agency, location = candidate
    try:
        soup = read_page(url)
        if agency == AUSTIN:
            records = read_austin_release(soup, published)
        elif agency == TRAVIS:
            records = read_travis_release(soup)
        else:
            records = []
        body = soup.select_one("article .coh-wysiwyg, main [itemprop=articleBody], article .entry-content")
        if agency == ROUND_ROCK:
            body = soup.select_one("main .elementor-widget-theme-post-content")
        text = " ".join(body.stripped_strings) if body else ""
        paragraphs = [p.get_text(" ", strip=True) for p in body.select("p")] if body else []
        return candidate, list(records), case_number(text), list(explicit_claims(paragraphs))
    except (requests.RequestException, ValueError) as exc:
        print(f"{agency} arrest release unavailable:", type(exc).__name__)
        return candidate, [], None, []


def official_release_arrests(now, news, *, bookings=None, editorial=None):
    bookings = bookings or {}
    candidates = [
        (row["url"], row["published_at"], agency, city)
        for row in news
        for agency, city, origin in (
            (AUSTIN, "Austin", AUSTIN_NEWS), (KILLEEN, "Killeen", KILLEEN_RSS),
            (ROUND_ROCK, "Round Rock", ROUND_ROCK_NEWS),
        )
        if urlsplit(row["url"]).netloc == urlsplit(origin).netloc
        and row.get("publication_topic") in {"reported arrest", "reported charges"}
    ][:5]
    candidates.extend(travis_candidates(now))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (url, released, agency, location), arrests, report, claims in pool.map(extract_candidate, candidates):
            index = {(name.casefold(), day, charge.casefold()) for name, day, charge, _, _ in arrests}
            release_date = released or (arrests[0][3] if arrests else None)
            for claim in claims:
                if not release_date or not now - timedelta(days=14) <= release_date <= now:
                    continue
                try:
                    arrest_day = datetime.strptime(claim.date, "%B %d, %Y").date()
                except ValueError:
                    continue
                if arrest_day > release_date.date():
                    continue
                key = (claim.name.casefold(), claim.date, claim.charge.casefold())
                if key in index:
                    continue
                evidence = bookings.get((url, report), []) if report else []
                name, _ = adult_booking({"name": claim.name, "age": claim.age}, evidence)
                if name:
                    arrests.append((name, claim.date, claim.charge, release_date, agency))
                    index.add(key)
                else:
                    # The newsroom item already has its own permanent public identifier.
                    for item in news:
                        if item["url"] == url:
                            item["arrest_confirmed"] = True
                            item["summary"] = (
                                f"{agency} reported an arrest on {claim.date}. "
                                f"Reported charge: {claim.charge}. "
                                + (f"Police report {report}. " if report else "")
                                + "A person charged with a crime is presumed innocent unless proven guilty."
                            )
                    if editorial is not None:
                        identifier = sha256((url + "#adult-" + sha256(claim.name.casefold().encode()).hexdigest()[:16]).encode()).hexdigest()[:24]
                        editorial.append(dict(
                            agency=agency, bulletin_url=url, report_number=report or "Not supplied",
                            bulletin_date=release_date.date().isoformat(), listed_time=None,
                            candidates=[dict(name=claim.name, age=claim.age, charge_line=claim.charge,
                                             name_disclosure="Explicitly disclosed by police",
                                             adulthood="Unknown" if claim.age is None else "Not verified as adult",
                                             photo_status="No authorized photo available for publication")],
                            verified=False, photo=False, duplicate=False, article_id=identifier,
                            name_status="The official release does not establish adulthood.",
                        ))
            seen = set()
            for name, arrest_date, charge, published, arresting in arrests:
                try:
                    date = datetime.strptime(arrest_date, "%B %d, %Y").date()
                except ValueError:
                    continue
                if not now - timedelta(days=14) <= published <= now or date > published.date() or name.casefold() in seen:
                    continue
                seen.add(name.casefold())
                # A reviewed record must match the exact release, report, and person.
                evidence = bookings.get((url, report), []) if report else []
                _, booking = adult_booking({"name": name}, evidence)
                photo = photo_reference(booking)
                photo_identity = (
                    urlsplit(booking["source_url"]).hostname, booking["booking_number"], normalized_name(name)
                ) if photo else None
                # A release can describe multiple people. Keep one article key per person.
                identifier = sha256(name.casefold().encode()).hexdigest()[:16]
                yield dict(
                    title=f"{location} | Arrest reported: {name}", url=url,
                    guid=url + "#adult-" + identifier,
                    summary=f"{agency} reported that {name} was arrested on {arrest_date} "
                            f"and faces a reported charge of {charge}."
                            + (f" Police report {report}. " if report else " ")
                            + "A person charged with a crime is presumed innocent unless proven guilty.",
                    date=format_datetime(published), image=None, agency=agency, official_release=url,
                    category="Verified arrests", reviewed_arrest=True, arrest_article=True, arrested_name=name,
                    photo_reference=photo, photo_identity=photo_identity,
                    details=[("Arrest date", arrest_date), ("Reported charges", charge),
                             ("Arresting agency", arresting), ("Location", location)]
                            + ([("Police report", report)] if report else []),
                )
