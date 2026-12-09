"""Send the existing Python editorial snapshot to the private Worker bridge."""
import hashlib
import hmac
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

import requests


def signed_headers(content, secret, timestamp):
    sent = str(timestamp)
    signature = hmac.digest(secret.encode(), sent.encode() + b"." + content, hashlib.sha256)
    return {
        "Content-Type": "application/json",
        "X-Editorial-Timestamp": sent,
        "X-Editorial-Signature": signature.hex(),
    }


def main():
    url = os.environ.get("FEEDSOVEREIGN_BRIDGE_URL")
    secret = os.environ.get("FEEDSOVEREIGN_BRIDGE_SECRET")
    if not url and not secret:
        return
    if not url or not secret or len(secret) < 32:
        raise SystemExit("Configure both editorial bridge secrets")
    endpoint = urlsplit(url)
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password \
            or endpoint.path != "/internal/editorial-snapshot" or endpoint.query or endpoint.fragment:
        raise SystemExit("Invalid editorial bridge URL")
    content = (Path(os.environ["FEEDSOVEREIGN_EDITORIAL_DIR"]) / "snapshot.json").read_bytes()
    if len(content) > 524288:
        raise SystemExit("Editorial snapshot exceeds the bridge limit")
    response = requests.post(url, data=content, timeout=(5, 15), allow_redirects=False,
                             headers=signed_headers(content, secret, time.time_ns() // 1_000_000))
    if response.status_code != 200:
        raise SystemExit(f"Editorial bridge returned HTTP {response.status_code}")


if __name__ == "__main__":
    main()
