#!/usr/bin/env python3
"""Fail closed unless a cache exactly covers the public trace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from cache_runtime import request_key


def trace_keys(path: Path) -> list[str]:
    keys: list[str] = []
    with path.open() as handle:
        for line_number, line in enumerate(handle, 1):
            row = json.loads(line)
            body: Any = row.get("body", row)
            key = request_key(body) if isinstance(body, dict) else None
            if key is None:
                raise ValueError(f"trace line {line_number} has no messages")
            keys.append(key)
    return keys


def main() -> int:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--trace", type=Path)
    source.add_argument("--manifest", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--expected-requests", type=int, default=120)
    args = parser.parse_args()

    if args.trace:
        keys = trace_keys(args.trace)
        request_count = len(keys)
    else:
        manifest = json.loads(args.manifest.read_text())
        keys = manifest.get("keys", [])
        request_count = manifest.get("request_count")
        if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
            raise ValueError("manifest keys must be a list of strings")

    document = json.loads(args.cache.read_text())
    entries = document.get("entries", {})
    if request_count != args.expected_requests:
        raise ValueError(
            f"expected {args.expected_requests} trace rows, found {request_count}"
        )
    missing = sorted(set(keys) - set(entries))
    extra = sorted(set(entries) - set(keys))
    empty = sorted(
        key
        for key, entry in entries.items()
        if not isinstance(entry, dict)
        or not isinstance(entry.get("text"), str)
        or not entry["text"]
    )
    if missing or extra or empty:
        raise ValueError(
            f"cache mismatch: missing={len(missing)}, extra={len(extra)}, "
            f"empty={len(empty)}"
        )
    print(
        f"CACHE_VALID requests={request_count} unique={len(set(keys))} "
        f"entries={len(entries)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
