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
from regional_sources import AUSTIN, AUSTIN_NEWS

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
        records = read_austin_release(soup, published) if agency == AUSTIN else read_travis_release(soup)
        return candidate, list(records)
    except (requests.RequestException, ValueError) as exc:
        print(f"{agency} arrest release unavailable:", type(exc).__name__)
        return candidate, []


def official_release_arrests(now, news):
    candidates = [
        (row["url"], row["published_at"], AUSTIN, "Austin")
        for row in news
        if urlsplit(row["url"]).netloc == urlsplit(AUSTIN_NEWS).netloc
        and row.get("publication_topic") == "reported arrest"
    ][:5]
    candidates.extend(travis_candidates(now))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (url, _, agency, location), arrests in pool.map(extract_candidate, candidates):
            for name, arrest_date, charge, published, arresting in arrests:
                try:
                    date = datetime.strptime(arrest_date, "%B %d, %Y").date()
                except ValueError:
                    continue
                if not now - timedelta(days=14) <= published <= now or date > published.date():
                    continue
                # A release can describe multiple people. Keep one article key per person.
                identifier = sha256(name.casefold().encode()).hexdigest()[:16]
                yield dict(
                    title=f"{location} | Arrest reported: {name}", url=url,
                    guid=url + "#adult-" + identifier,
                    summary=f"{agency} reported that {name} was arrested on {arrest_date} "
                            f"and faces a reported charge of {charge}. "
                            "A person charged with a crime is presumed innocent unless proven guilty.",
                    date=format_datetime(published), image=None, agency=agency, official_release=url,
                    category="Verified arrests", reviewed_arrest=True, arrest_article=True,
                    details=[("Arrest date", arrest_date), ("Reported charges", charge),
                             ("Arresting agency", arresting), ("Location", location)],
                )
