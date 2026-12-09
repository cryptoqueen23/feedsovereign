"""Persistent editorial exclusions, keyed by exact published article URL or GUID."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def key(value):
    return hashlib.sha256(value.strip().encode()).hexdigest()

def exclusions():
    return set(json.loads((ROOT / "editorial_exclusions.json").read_text()))

def excluded(*values):
    blocked = exclusions()
    return any(key(v) in blocked for v in values if v)
