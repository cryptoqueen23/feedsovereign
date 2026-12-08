# FeedSovereign

**Your sources. Your feeds. Your freedom.**

An early-stage RSS monitor and feed generator for public websites. The first demonstration monitors Gatesville ISD and produces standards-based RSS 2.0 with short attributed summaries and links to original sources.

## First version

- Automatically discover native RSS/Atom feeds before considering HTML extraction.
- Fetch supported public feeds and produce valid RSS 2.0 in `public/feeds/gatesville-isd.xml`.
- Keep entries deduplicated and include titles, source links, publication dates, and short text summaries when available.
- Update on a five-minute **target** schedule via GitHub Actions (execution timing is not guaranteed).
- Host RSS output via GitHub Pages **after Pages is manually enabled**.
- No AI APIs, VPS, payments, or credentials required.

## Safety and accuracy

This is an initial prototype, not a general-purpose extraction service. The tool does not invent events, advertisements, dates, locations, or quotations. Spanish translations are not yet implemented. JS-rendered sites may not be supported. An empty output means the source could not be extracted reliably, not that the organization published nothing.

## Setup

1. Install Python 3.12 and run `python -m pip install -r requirements.txt`.
2. Run `python scripts/build_feeds.py`.
3. Inspect `public/feeds/gatesville-isd.xml` and `public/index.html`.
4. Open repository **Settings → Pages → Build and deployment → GitHub Actions** to publish the output.

Published URL, once enabled: `https://cryptoqueen23.github.io/feedsovereign/feeds/gatesville-isd.xml`.

The first extractor uses native feeds when found, then a conservative HTML article-link fallback. It may need site-specific selectors to work with Gatesville ISD; always verify extracted results before publishing a branded product.

## License

All rights reserved pending the owner's commercial licensing decision.

## Public safety sources

The [public safety RSS](https://cryptoqueen23.github.io/feedsovereign/feeds/mugshots-gone-wild.xml)
contains police bulletin summaries, reviewed arrests and criminal justice releases.
The [Central Texas Public Safety Alerts feed](https://cryptoqueen23.github.io/feedsovereign/feeds/central-texas-public-safety-alerts.xml)
contains official county safety notices. The Bell County Fire Marshal publishes its
[burn ban status](https://www.bellcountytx.com/departments/fire_marshal/burn_ban_status.php),
and [Lampasas County Emergency Management](https://www.co.lampasas.tx.us/page/lampasas.Emergency)
links to its wildfire guidance. The notices link to their original sources. Feed
items omit publication dates where the source gives no publication timestamp.
A failed or unrecognized county response is skipped independently.

The [Coryell County jail roster](https://coryellcountysheriff.com/jail-roster/) is
a public eFORCE embed. Its JavaScript calls
`POST /inmatelist/InmateList.asmx/GetInmateWidgetData` with an `X-Api-Key`
header on the provider domain. The script returned HTTP 200 as JavaScript, but
the API returned HTTP 401 without a key. The embed supplies a widget key for
the sheriff's page. Feed ingestion needs provider confirmation of a supported
integration and its access terms. The feed builder uses the Copperas Cove
bulletins for automated Coryell coverage. Bell County's linked inmate inquiry
returned HTTP 503 from the build environment, and the Lampasas County Sheriff
page did not expose a public booking feed. The arrest feed uses independent Copperas Cove PDF, Killeen RSS, and Temple
city-news HTML readers. Killeen and Temple releases retain their original URLs.
The Temple list returned no eligible criminal justice releases in the live
14-day window. The Gatesville Police page returned HTTP 403 from the build
environment, so no Gatesville blotter adapter is active. The Coryell, Bell and
Lampasas Sheriff sources remain unavailable for automated booking ingestion.

### Private editorial review

From the repository root, build with the editorial output directory set and
start the loopback-only dashboard:

```sh
FEEDSOVEREIGN_EDITORIAL_DIR=.editorial python scripts/build_feeds.py
python scripts/editorial.py
```

Open `http://127.0.0.1:8765` on the same computer. The dashboard shows agency
status, extracted candidates, missing fields, available photo references,
ambiguous records, review decisions and article URLs. The generated
`.editorial/` directory is excluded from Git and Pages. Do not expose the
dashboard over a public interface.

For a bulletin with a single named arrestee, verify the full name, exact
police report and adult age at booking against an authorized official booking
record. Enter its public HTTPS citation and the details actually disclosed
by that record. The dashboard records this match under the original bulletin
URL and report number. Approve only if the official source discloses the name,
confirms the arrest and you are authorized to use it. Set photo permission
only if the official image may be republished and directly embedded. Leave
unknown fields empty. Reports with multiple candidate names require manual
resolution and stay anonymous. Draft edits and rejections do not approve
publication.

For local builds the publisher reads approvals from `.editorial/evidence.json`
when `FEEDSOVEREIGN_EDITORIAL_DIR` is set. For GitHub Pages, put the same
approved JSON in the private Actions secret `FEEDSOVEREIGN_BOOKING_EVIDENCE`.
The public PR workflow uses no approved private evidence. Rebuild after
changing decisions. This review flow does not request provider credentials,
query restricted sources, or include internal review fields in RSS or Pages.

