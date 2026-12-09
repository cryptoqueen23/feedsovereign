"""Private local campaign administration. Supply the saved plan to the Pages build."""

import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from advertising import empty_plan, validate_plan
from publication import PUBLICATION

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / ".advertising" / "campaigns.json"
HOST = "127.0.0.1:8766"
TOKEN = secrets.token_urlsafe(32)

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f1ec;color:#142629;font:16px system-ui}
header,main{max-width:1120px;margin:auto;padding:1.5rem}
header{padding-top:2.5rem}h1{font:700 2.6rem Georgia,serif;margin:.2rem 0}p{line-height:1.5}
.columns{display:grid;grid-template-columns:1fr 2fr;gap:1.2rem;align-items:start}
section,details{background:#fff;border:1px solid #d6ddd8;border-radius:10px;padding:1.1rem;margin-bottom:1rem}
h2{margin:.1rem 0 1rem;font-size:1.25rem}label{display:grid;gap:.3rem;margin:.7rem 0;font-weight:600}
input,select,textarea,button{font:inherit;padding:.52rem;border:1px solid #aab9b6;border-radius:5px;min-width:0}
textarea{min-height:5rem}button{background:#1c554c;color:white;cursor:pointer}
summary{cursor:pointer;font-weight:650}a{color:#164f45}.dates{display:grid;grid-template-columns:1fr 1fr;gap:.7rem}
.notice{background:#e4efe9;padding:.8rem;border-radius:6px}img{max-width:100%;margin-top:.7rem}
small{color:#435b55}.check{display:flex;align-items:center;gap:.5rem}
@media(max-width:740px){.columns,.dates{grid-template-columns:1fr}}
"""


def read_plan():
    return validate_plan(json.loads(PLAN.read_text())) if PLAN.exists() else empty_plan()


def save_plan(plan):
    validate_plan(plan)
    PLAN.parent.mkdir(mode=0o700, exist_ok=True)
    temp = PLAN.with_suffix(".tmp")
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
        json.dump(plan, stream, indent=2)
    temp.replace(PLAN)


def escape(value):
    return html.escape(str(value), quote=True)


def field(label, key, row, kind="text", required=True):
    return (f'<label>{label}<input name="{key}" type="{kind}" '
            f'value="{escape(row.get(key, ""))}" {"required" if required else ""}></label>')


def form(action, fields, row=None):
    identifier = escape(row["id"]) if row else ""
    return (f'<form method="post"><input type="hidden" name="action" value="{action}">'
            f'<input type="hidden" name="id" value="{identifier}">'
            f'<input type="hidden" name="token" value="{TOKEN}">{fields}'
            f'<button>Save</button></form>')


def advertiser_form(row):
    return form("advertisers", field("Business name", "name", row)
                + field("Contact email", "email", row, "email", False)
                + field("Private notes", "notes", row, required=False), row or None)


def option(value, title, selected):
    mark = " selected" if selected else ""
    return f'<option value="{escape(value)}"{mark}>{escape(title)}</option>'


def campaign_form(row, advertisers):
    options = "".join(option(a["id"], a["name"], a["id"] == row.get("advertiser_id")) for a in advertisers)
    counties = "".join(option(c, c, c in row.get("counties", [])) for c in PUBLICATION["county_feeds"])
    formats = "".join(option(m, m, m == row.get("image_type")) for m in ("image/jpeg", "image/png", "image/webp"))
    enabled = "checked" if row.get("enabled") else ""
    fields = (
        f'<label>Advertiser<select name="advertiser_id" required>{options}</select></label>'
        + field("Sponsored headline", "headline", row)
        + f'<label>Sponsored copy<textarea name="summary" required>{escape(row.get("summary", ""))}</textarea></label>'
        + field("Destination link", "destination", row, "url")
        + field("Campaign image URL", "image_url", row, "url")
        + f'<div class="dates"><label>Image format<select name="image_type">{formats}</select></label>'
        + field("Image size in bytes", "image_bytes", row, "number") + "</div>"
        + '<div class="dates">' + field("Start date", "starts", row, "date")
        + field("Expiration date", "expires", row, "date") + "</div>"
        + field("Price (USD)", "price", row)
        + f'<label>County targeting<select name="counties" multiple size="5">{counties}</select>'
          '<small>Leave empty for regional placement.</small></label>'
        + f'<label class="check"><input type="checkbox" name="enabled" {enabled}> Enable campaign</label>'
    )
    return form("campaigns", fields, row or None)


def render(plan, notice=""):
    advertisers = plan["advertisers"]
    advertiser_list = "".join(
        f'<details><summary>{escape(row["name"])}</summary>{advertiser_form(row)}</details>'
        for row in advertisers
    )
    campaigns = "".join(
        f'<details><summary>{escape(row["headline"])}</summary>{campaign_form(row, advertisers)}'
        f'<img src="{escape(row["image_url"])}" alt="Campaign creative" loading="lazy"></details>'
        for row in plan["campaigns"]
    )
    cap = form("limit", field("Maximum sponsored posts per day", "daily_limit", plan, "number"))
    status = f'<p class="notice" role="status">{escape(notice)}</p>' if notice else ""
    creation = campaign_form({}, advertisers) if advertisers else "<p>Add an advertiser to create a campaign.</p>"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Advertising · FeedSovereign</title><style>{STYLE}</style>
<header><small>{escape(PUBLICATION["brand"])}</small><h1>Advertising</h1>
<p>Manage advertisers, campaigns, and sponsored feed frequency.</p></header>
<main>{status}<div class="columns"><div><section><h2>Daily frequency</h2>{cap}</section>
<section><h2>Advertisers</h2>{advertiser_list}
<details><summary>Add advertiser</summary>{advertiser_form({})}</details></section></div>
<section><h2>Campaigns</h2>{campaigns}<details open><summary>Add campaign</summary>{creation}</details></section>
</div></main></html>"""


def apply_form(plan, fields):
    def one(key):
        return fields.get(key, [""])[0].strip()

    action, identifier = one("action"), one("id")
    if action == "limit":
        plan["daily_limit"] = int(one("daily_limit"))
        return validate_plan(plan)
    if action == "advertisers":
        row = {key: one(key) for key in ("name", "email", "notes")}
    elif action == "campaigns":
        row = {key: one(key) for key in (
            "advertiser_id", "headline", "summary", "destination", "image_url",
            "image_type", "starts", "expires", "price",
        )}
        row.update(image_bytes=int(one("image_bytes")), counties=fields.get("counties", []),
                   enabled=one("enabled") == "on")
    else:
        raise ValueError("Unknown dashboard action.")
    row["id"] = identifier or uuid4().hex
    if identifier:
        for index, existing in enumerate(plan[action]):
            if existing["id"] == identifier:
                plan[action][index] = row
                break
        else:
            raise ValueError("Record was not found.")
    else:
        plan[action].append(row)
    return validate_plan(plan)


class Dashboard(BaseHTTPRequestHandler):
    def send_page(self, text, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; img-src https:; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(text.encode())

    def allowed(self):
        if self.headers.get("Host") == HOST and urlsplit(self.path).path == "/":
            return True
        self.send_error(404)
        return False

    def do_GET(self):
        if self.allowed():
            self.send_page(render(read_plan()))

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError("Invalid form size.")
            fields = parse_qs(self.rfile.read(size).decode())
            if not secrets.compare_digest(fields.get("token", [""])[0], TOKEN):
                self.send_error(403)
                return
            save_plan(apply_form(read_plan(), fields))
        except (ValueError, TypeError) as error:
            self.send_page(render(read_plan(), str(error)), 400)
            return
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 8766), Dashboard) as server:
        print("Advertising dashboard at http://127.0.0.1:8766", flush=True)
        server.serve_forever()
