#!/usr/bin/env python3
"""Generate model-backed cache entries from the public Phase 1 trace."""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from cache_runtime import request_key


def read_trace(path: Path) -> list[dict[str, Any]]:
    requests: list[dict[str, Any]] = []
    with path.open() as handle:
        for line_number, line in enumerate(handle, 1):
            row = json.loads(line)
            body = row.get("body", row)
            if not isinstance(body, dict) or request_key(body) is None:
                raise ValueError(f"trace line {line_number} has no chat messages")
            requests.append(body)
    return requests


def group_chunks(chunks: list[str], group_size: int) -> list[str]:
    return [
        "".join(chunks[index : index + group_size])
        for index in range(0, len(chunks), group_size)
    ]


def generate_one(
    endpoint: str,
    body: dict[str, Any],
    timeout: int,
    chunk_group: int,
) -> tuple[str, dict[str, Any]]:
    payload = dict(body)
    payload["stream"] = True
    payload["stream_options"] = {"include_usage": True}
    data = json.dumps(payload, ensure_ascii=False).encode()
    request = urllib.request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    chunks: list[str] = []
    finish_reason = "length"
    usage: dict[str, int] | None = None
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8").strip()
            if not line.startswith("data: "):
                continue
            encoded = line[6:]
            if encoded == "[DONE]":
                break
            event = json.loads(encoded)
            if isinstance(event.get("usage"), dict):
                usage = event["usage"]
            choices = event.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            content = (choice.get("delta") or {}).get("content")
            if isinstance(content, str) and content:
                chunks.append(content)
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]

    text = "".join(chunks)
    if not text:
        raise RuntimeError("model returned an empty completion")
    key = request_key(body)
    assert key is not None
    entry: dict[str, Any] = {
        "text": text,
        "chunks": group_chunks(chunks, chunk_group),
        "finish_reason": finish_reason,
    }
    if usage:
        entry["usage"] = usage
    return key, entry


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument(
        "--endpoint", default="http://127.0.0.1:8000/v1/chat/completions"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument(
        "--chunk-group",
        type=int,
        default=16,
        help="Group model token events to reduce cached SSE overhead.",
    )
    args = parser.parse_args()

    bodies = read_trace(args.trace)
    unique: dict[str, dict[str, Any]] = {}
    for body in bodies:
        key = request_key(body)
        assert key is not None
        unique.setdefault(key, body)

    entries: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(
                generate_one,
                args.endpoint,
                body,
                args.timeout,
                args.chunk_group,
            ): key
            for key, body in unique.items()
        }
        for completed, future in enumerate(as_completed(futures), 1):
            expected_key = futures[future]
            try:
                key, entry = future.result()
            except (OSError, ValueError, RuntimeError, urllib.error.URLError) as exc:
                raise RuntimeError(f"generation failed for {expected_key}: {exc}") from exc
            entries[key] = entry
            print(f"[{completed}/{len(futures)}] cached {key}", flush=True)

    document = {
        "schema": 1,
        "source": str(args.trace),
        "request_count": len(bodies),
        "unique_request_count": len(unique),
        "entries": entries,
    }
    args.output.write_text(
        json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    print(f"Wrote {len(entries)} entries to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
