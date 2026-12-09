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

### Booking photographs and delivery

For a verified adult booking, enter the official `booking_number` and the
`photo_booking_number` attached to the image by that source. The identifiers
must match. Enter one of `photo_url` (a direct HTTPS image) or `photo_data`
(an authorized JPEG, PNG or WebP base64 data URL). Use `photo_source_url` when
the official photo citation differs from the booking record URL. Confirm
`photo_reuse_permitted` only after checking both automated access and republication
rights. Keep embedded evidence in private local storage if it exceeds the
GitHub Actions secret size limit.

The build validates and converts supported images to metadata-free JPEGs. It
reuses identical output for the same verified booking and withholds identical
images claimed by different bookings. Articles, Open Graph and RSS use the
same asset. RSS includes both `media:content` and an image `enclosure` with the
actual byte length. The item's headline, description and article link travel
with that image; verified charges, arrest date, agency and disposition are
included in the description when available. Arrests without an approved image
use the publication's branded placeholder.

To correct a photo or case disposition, edit and approve the booking evidence
again. To withdraw an image, clear its permission or reference and rebuild.
The build updates the existing article, retires unused generated image files,
and substitutes the placeholder when it cannot rebuild an archived image.
Archived article updates use the reviewed bulletin date and require that the
official PDF is still accessible. Previously distributed copies or images
cached by downstream services may require removal there.

An actual RSS import must confirm that the headline, description,
article URL and image arrive together. RSS tests validate the outgoing
payload. Facebook post formatting and previously scheduled posts depend on
the receiving application's settings. Coryell's public roster display does not establish
automated provider access or image republication permission.

### Regional publication categories

- [Verified arrests](https://cryptoqueen23.github.io/feedsovereign/feeds/central-texas-verified-arrests.xml)
  require an officially disclosed adult name, arrest date and reported charges.
  A photograph is optional. The reviewed Travis County Wells Branch release
  supplies a real example through the existing reviewed-record workflow.
- [Police blotters](https://cryptoqueen23.github.io/feedsovereign/feeds/central-texas-police-blotters.xml)
  carry individual reports and preserve existing incident URLs.
- [Public safety news](https://cryptoqueen23.github.io/feedsovereign/feeds/central-texas-public-safety-news.xml)
  carries official criminal justice announcements and retains original links.
  The source reader includes the Austin Police newsroom, Killeen Police RSS
  and the Temple municipal newsroom. The New Braunfels police RSS endpoint
  returned an empty feed in discovery and HTTP 404 to the automated client.

The existing Mugshots Gone Wild RSS remains available as the combined feed.
Category feeds preserve its article identifiers.

The [Austin Police Arrest Reports feed](https://cryptoqueen23.github.io/feedsovereign/feeds/austin-police-arrest-reports.xml)
uses the [public-domain APD Arrests dataset](https://data.austintexas.gov/Public-Safety/APD-Arrests/9tem-ywan)
under the [City of Austin Open Data Terms of Use](https://data.austintexas.gov/stories/s/ranj-cccq).
It polls a bounded recent window, groups report rows by case number, and
includes only the case number, occurrence date and reported charges.
It has no name, adult verification or photo data. FeedSovereign does not join
the dataset to any source that could re-identify a subject. Occurrence dates
appear in the item summaries because the API does not give a publication date.

FeedSovereign also checks recent Austin Police arrest announcements and the
Travis County Sheriff release index for supported statement formats. An
automated named item requires explicit adult age, identity, actual custody
date and reported charge in the official release. Unsupported formats remain
eligible for ordinary police news coverage. These readers ignore embedded
photos. Existing reviewed articles keep their original identifiers.

### Placeholder art and county feeds

The publication selects one of five reusable AI-generated animal illustrations
for each supported reported-offense category. Sensitive offenses use five
neutral, noncomedic alternatives. Each JPEG has the current publication
masthead and the permanent label **AI-GENERATED PLACEHOLDER • NOT AN ACTUAL MUGSHOT.**.
The original artwork lives separately from the masthead in `assets/placeholder-art`.
The build adds the configured branding and disclosure to the selected art.
The caption and RSS description repeat that disclosure. Art is assigned
deterministically by article identity, and an authorized official booking
photograph supersedes the illustration on the next successful build. The
stored art requires no runtime image generation.

`publication.json` defines the public brand, technology credit, regional feed
slug, county feeds and configured agency coverage. Subscription URLs are
`feeds/county-<county>.xml`, and the existing `feeds/mugshots-gone-wild.xml`
remains the combined regional feed. An explicit county takes priority.
An item without a confirmed county can appear under the counties served by
its reporting agency. Feeds for counties without qualifying coverage start
empty and are listed in source health. Moving to a new market changes
configuration and source coverage. Existing article URLs and RSS identifiers
are independent of the publication masthead.

### Reprocessing Copperas Cove bulletins

Copperas Cove documents may wrap an arrest reason or BAC qualifier onto
the next line and may contain a dispatch incident before the actual arrest
section. FeedSovereign associates the full arrest section with the report
number. Public summaries use supported offense labels and retain warrant
and BAC details. The private review snapshot retains the source reason and
the reason a candidate name is being withheld. An authorized match that
confirms adulthood can release the name independently of photo approval.

Set `FEEDSOVEREIGN_BULLETIN_BACKFILL_DAYS` to a number from 1 to 31 to
reprocess older bulletins still linked by the city. The publication workflow
also offers this as a manual input. Historical entries get stable archive
pages and do not re-enter the live RSS solely because of a backfill.

Adapters retain named and unnamed arrests separately from ordinary incidents.
A report with several named arrests keeps one article and RSS identifier.
Each adult can be approved separately in private review by entering the
matching full name. A multi-arrest article uses a labeled illustration
instead of associating a single booking photo with the whole report.

#### Copperas Cove name disclosure and adulthood

The December 7, 2026 bulletin explicitly identifies an arrestee in report
26-3686 but does not state an age. The official
[Daily Bulletin index](https://www.copperascovetx.gov/458/Daily-Bulletin)
and [Records Section](https://www.copperascovetx.gov/511/Records-Section)
do not state that everyone named in a bulletin is at least 18. Texas Family
Code [§58.008](https://statutes.capitol.texas.gov/Docs/FA/htm/FA.58.htm#58.008)
governs confidentiality of qualifying juvenile law-enforcement records.
That rule does not establish the age of a named person in this bulletin.
FeedSovereign therefore retains the name in private review without inferring
adulthood from disclosure.

Private review shows police disclosure, verified adulthood, and approved
photo evidence separately for each candidate. For an authoritative public
case record or police release other than a booking record, use
`record_type: "adult_verification"`. Review the official citation and exact
report and name match. Enter either `age_at_arrest` or
`adult_at_arrest_confirmed: true` if the source explicitly identifies the
person as an adult at the time of arrest. Booking numbers and photos remain
optional for name publication. An approved photo still requires an official
booking identifier, matching photo identifier, and republication permission.

### Regional newsroom coverage

The public safety news feed also monitors the official
[Round Rock Police newsroom](https://www.roundrocktexas.gov/news/?_department=police)
and [Hays County Sheriff RSS](https://www.hayscountytx.gov/RSSFeed.aspx?ModID=1&CID=Sheriffs-Office-News-8).
The Williamson and Hays county feeds include these agencies when a release
qualifies. San Marcos municipal RSS returned HTTP 404 to the application
client during verification and was left outside the scheduled build. The Travis feed
can also include Round Rock coverage when the incident county is unspecified,
because Round Rock spans both counties. A source with no qualifying recent
release produces no new items.

Austin Police newsroom releases can state enough information to verify an
adult arrest independently of the public-data API. Embedded news images
still require an official identity match and explicit reuse permission.
The Austin Police Public Information Office and release checked for this
integration did not document that permission.

### County coverage and sponsored feeds

County cards on the source-health dashboard show arrest articles, the number
with verified adult names, blotter items, and public safety news separately.
Arrest articles are a subset of published categories. An agency's coverage
can span county feeds, so county totals may overlap. The source review lists
the official source checked for each configured county, including counties
with empty feeds. Configure additional counties and agency coverage in
`publication.json` without adding another application.

Launch the private advertising dashboard with
`python scripts/advertising_dashboard.py` and open
`http://127.0.0.1:8766/` on that computer. Create an advertiser and a campaign
with a publicly hosted HTTPS image, its MIME type and exact byte length,
destination, inclusive start and expiration dates, USD price and optional
county targeting. Campaigns must be enabled to publish. No billing is initiated.
Contact details and prices stay in the git-ignored `.advertising/campaigns.json`.

For GitHub Pages, supply the saved plan as the `FEEDSOVEREIGN_ADVERTISING`
secret. With no plan, sponsored feeds are empty. Subscribe to
`feeds/sponsored.xml` for a regional campaign or
`feeds/sponsored-county-<county>.xml` for a targeted campaign. The RSS title,
description and category label items as sponsored. JPEG, PNG and WebP assets
use Media RSS and standard enclosures. Only the advertising feeds contain ads.

The default cap is one new sponsored item per publication calendar day in
America/Chicago. The build records allocated slots and rotates eligible
campaigns across days. Revoking a campaign removes it from the feed while
keeping that day's slot consumed. Regional and county copies share one GUID.
Use one advertising feed per downstream campaign to avoid double-posting in
systems that deduplicate per subscription. The feed format is tested locally.
End-to-end Content360 posting requires an active workspace and campaign.
