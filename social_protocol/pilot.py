"""Canonical JSON serialization, content digests and JSON output helpers."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path


def encoded(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(value) -> str:
    return sha256(encoded(value)).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
