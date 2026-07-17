#!/usr/bin/env python3
"""Extract the generated cache payload from an Athena artifact bundle."""

from __future__ import annotations

import argparse
import base64
import json
import re
import zipfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    with zipfile.ZipFile(args.artifacts) as archive:
        server_logs = [
            name
            for name in archive.namelist()
            if name.endswith("inference-server-h200-1gpu.log")
        ]
        if len(server_logs) != 1:
            raise ValueError(f"expected one server log, found {server_logs}")
        log = archive.read(server_logs[0]).decode("utf-8")

    match = re.search(
        r"CACHE_B64_BEGIN\s+([A-Za-z0-9+/=]+)\s+CACHE_B64_END",
        log,
    )
    if not match:
        raise ValueError("cache payload markers were not found in server log")
    decoded = base64.b64decode(match.group(1), validate=True)
    document = json.loads(decoded)
    entries = document.get("entries")
    if document.get("schema") != 1 or not isinstance(entries, dict):
        raise ValueError("decoded payload is not a schema-1 semantic cache")

    args.output.write_bytes(decoded)
    print(f"CACHE_EXTRACTED entries={len(entries)} bytes={len(decoded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
