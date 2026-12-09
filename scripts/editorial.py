"""Local-only review dashboard. Start after running a build with editorial output."""

import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
from urllib.parse import parse_qs

from booking_verification import EVIDENCE_TYPES, normalized_name, verified_booking

FIELDS = (
    "arrest_datetime", "charges", "arresting_agency", "city", "county",
    "booking_number", "disposition", "photo_url", "photo_data", "photo_booking_number", "photo_source_url",
)
STATE = Path(os.environ.get("FEEDSOVEREIGN_EDITORIAL_DIR", ".editorial")).resolve()
TOKEN = secrets.token_urlsafe(32)
CSS = """
body{margin:2rem auto;padding:0 1rem;max-width:72rem;font:16px system-ui;color:#192c37}
article{border-top:1px solid #becbd0;padding:1rem 0}
label{display:block;margin:.8rem 0 .25rem}textarea{box-sizing:border-box;width:100%;font:14px monospace}
button{padding:.5rem 1rem;margin:.5rem .5rem 0 0}
"""


def read(name, default):
    path = STATE / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(name, value):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    final = STATE / name
    temp = final.with_suffix(".tmp")
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
        json.dump(value, stream, indent=2)
    temp.replace(final)


def handle_review(record, decision, value, drafts, approved):
    key = record["article_id"]
    names = record["candidates"]
    supplied = value.get("arrested_name")
    selected = [row for row in names if isinstance(supplied, str)
                and normalized_name(supplied) == normalized_name(row["name"])]
    identity = selected[0]["name"] if len(selected) == 1 else None
    if decision == "edit":
        drafts[key] = {"decision": "awaiting verification", "evidence": value}
        return
    if decision not in {"approve", "reject"}:
        raise ValueError("Unknown review decision.")
    kind = value.get("record_type", "booking_verification")
    if decision == "approve" and (kind not in EVIDENCE_TYPES or not identity or not verified_booking([dict(value, reviewed=True)], identity)):
        raise ValueError("Approval requires one matching named adult and an authorized record.")
    if decision == "reject" and len(names) > 1 and not identity:
        raise ValueError("Enter the arrestee name to reject a record with multiple candidates.")
    identity_key = normalized_name(identity) if identity else None
    approved[:] = [
        row for row in approved
        if (row["bulletin_url"], row["report_number"]) != (record["bulletin_url"], record["report_number"])
        or (identity_key is not None and isinstance(row.get("arrested_name"), str)
            and normalized_name(row["arrested_name"]) != identity_key)
    ]
    reviewed = dict(
        record_type=kind if decision == "approve" else "booking_verification", reviewed=True,
        bulletin_url=record["bulletin_url"], report_number=record["report_number"],
        bulletin_date=record.get("bulletin_date"),
    )
    if decision == "reject":
        approved.append(dict(reviewed, rejected=True, arrested_name=identity))
        drafts[key] = {"decision": "rejected", "evidence": value}
    else:
        approved.append(dict(value, **reviewed))
        drafts[key] = {"decision": "approved", "evidence": value}


def card(record, state):
    evidence = state.get("evidence", {})
    missing = ", ".join(key.replace("_", " ") for key in FIELDS if not evidence.get(key))
    candidates = "; ".join(
        f'{row["name"]} ({row["charge_line"]}) · Name: {row.get("name_disclosure", "Disclosed")} '
        f'· Adulthood: {row.get("adulthood", "Unknown")} '
        f'· Photo: {row.get("photo_status", "No authorized photo on file")}'
        for row in record["candidates"]
    ) or "No unambiguous name in arrest field"
    template = {
        "source_url": "", "source_authorized": False, "name_public": False,
        "record_type": "booking_verification", "arrest_verified": False, "arrested_name": "",
        "age_at_booking": None, "age_at_arrest": None, "adult_at_arrest_confirmed": False,
        "texas_adult_proceeding_confirmed": False, "age17_editorial_approved": False,
        "photo_reuse_permitted": False,
    }
    template.update({field: [] if field == "charges" else "" for field in FIELDS})
    template.update(evidence)
    published = "https://cryptoqueen23.github.io/feedsovereign/incidents/" + record["article_id"] + ".html"
    status = state.get("decision", "verified" if record["verified"] else "awaiting verification")
    photo = "permitted" if record["photo"] else "listed in review" if (evidence.get("photo_url") or evidence.get("photo_data")) else "unavailable"
    duplicates = " · Duplicate or multiple candidates" if record["duplicate"] else ""
    return f"""
    <article><h2>{html.escape(record['agency'])} · {html.escape(record['report_number'])}</h2>
    <p>{html.escape(record['bulletin_date'])} · {html.escape(status)} · Photo {photo}{duplicates}</p>
    <p>{html.escape(candidates)}</p>
    <p>{html.escape(record.get("name_status", ""))}</p><p>Missing evidence fields: {html.escape(missing or 'None')}</p>
    <p><a href="{html.escape(record['bulletin_url'])}">Bulletin</a> · <a href="{published}">Article URL</a></p>
    <form method="post">
      <input type="hidden" name="token" value="{TOKEN}">
      <input type="hidden" name="record" value="{record['article_id']}">
      <label for="evidence-{record['article_id']}">Reviewed official booking or adulthood evidence (JSON)</label>
      <textarea id="evidence-{record['article_id']}" name="evidence" rows="12">{html.escape(json.dumps(template, indent=2))}</textarea>
      <button name="decision" value="edit">Save edit</button>
      <button name="decision" value="approve">Approve</button>
      <button name="decision" value="reject">Reject</button>
    </form></article>"""


class EditorialHandler(BaseHTTPRequestHandler):
    def render(self, message="", status=200):
        snapshot = read("snapshot.json", {"sources": {}, "records": []})
        reviews = read("reviews.json", {})
        counts = "".join(
            f"<li>{html.escape(agency)} · {row['count']} extracted · {html.escape(row['status'])}</li>"
            for agency, row in snapshot["sources"].items()
        )
        records = "".join(card(record, reviews.get(record["article_id"], {})) for record in snapshot["records"])
        body = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Editorial review</title>'
                f'<style>{CSS}</style><main><h1>Editorial review</h1><p role="status">{html.escape(message)}</p>'
                f'<h2>Agency sources</h2><ul>{counts}</ul><h2>Arrest reports</h2>{records}</main></html>')
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != "127.0.0.1:8765":
            self.send_error(404)
            return
        self.render()

    def do_POST(self):
        if self.path != "/" or self.headers.get("Host") != "127.0.0.1:8765":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 9_000_000:
                raise ValueError("Invalid form size.")
            field = parse_qs(self.rfile.read(size).decode())
            if not secrets.compare_digest(field["token"][0], TOKEN):
                self.send_error(403)
                return
            snapshot = read("snapshot.json", {"records": []})
            record = next(row for row in snapshot["records"] if row["article_id"] == field["record"][0])
            decision = field["decision"][0]
            value = json.loads(field["evidence"][0])
            if not isinstance(value, dict):
                raise ValueError("Evidence must be a JSON object.")
            drafts, approved = read("reviews.json", {}), read("evidence.json", [])
            handle_review(record, decision, value, drafts, approved)
            save("evidence.json", approved)
            save("reviews.json", drafts)
        except (KeyError, StopIteration, ValueError) as exc:
            self.render(str(exc), 400)
            return
        self.render("Review saved. Approved changes apply on the next feed build.")


if __name__ == "__main__":
    if STATE.is_relative_to((Path(__file__).resolve().parents[1] / "public").resolve()):
        raise SystemExit("Editorial data must stay outside public/")
    with HTTPServer(("127.0.0.1", 8765), EditorialHandler) as server:
        print("Editorial review at http://127.0.0.1:8765", flush=True)
        server.serve_forever()
