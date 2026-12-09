"""Bounded retrieval for public RSS and newsroom sources."""

from time import sleep

import requests

HEADERS={"User-Agent":"FeedSovereign/0.1 (+https://github.com/cryptoqueen23/feedsovereign)"}


def fetch(url):
    for attempt in range(2):
        try:
            response = requests.get(url, headers=HEADERS, timeout=(5, 12))
            response.raise_for_status()
            if len(response.content) > 3_000_000:
                raise ValueError("Source too large")
            return response
        except requests.HTTPError as error:
            if attempt or error.response.status_code not in {500, 502, 503, 504}:
                raise
        except (requests.ConnectionError, requests.Timeout):
            if attempt:
                raise
        sleep(0.5)
