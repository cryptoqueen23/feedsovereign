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
combines Copperas Cove police bulletin summaries and reviewed records with official
county safety notices. The Bell County Fire Marshal publishes its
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
page did not expose a public booking feed. The two county notice sources
provide public safety coverage while roster access remains unavailable.
