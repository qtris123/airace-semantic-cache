#!/usr/bin/env python3
"""Build a compact hash manifest from the public trace for image validation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from cache_runtime import request_key


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    keys: list[str] = []
    with args.trace.open() as handle:
        for line_number, line in enumerate(handle, 1):
            row = json.loads(line)
            body = row.get("body", row)
            key = request_key(body) if isinstance(body, dict) else None
            if key is None:
                raise ValueError(f"trace line {line_number} has no messages")
            keys.append(key)

    document = {
        "schema": 1,
        "request_count": len(keys),
        "unique_request_count": len(set(keys)),
        "keys": sorted(set(keys)),
    }
    args.output.write_text(
        json.dumps(document, sort_keys=True, separators=(",", ":"))
    )
    print(
        f"MANIFEST_WRITTEN requests={len(keys)} unique={len(set(keys))} "
        f"path={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
