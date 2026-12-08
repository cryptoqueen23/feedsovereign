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
