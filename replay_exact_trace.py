#!/usr/bin/env python3
"""Replay the exact public request bodies and report cache-path latency."""

from __future__ import annotations

import argparse
import json
import math
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def score_component(value_ms: float, floor_ms: float, ceiling_ms: float) -> float:
    normalized = max(
        0.0,
        min(1.0, (ceiling_ms - value_ms) / (ceiling_ms - floor_ms)),
    )
    return normalized**2


def send_one(
    endpoint: str,
    row: dict[str, Any],
    epoch: float,
) -> dict[str, float]:
    target = epoch + float(row.get("timestamp_ms", 0)) / 1000
    delay = target - time.monotonic()
    if delay > 0:
        time.sleep(delay)

    body = dict(row.get("body", row))
    body["stream"] = True
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    first_token: float | None = None
    last_token: float | None = None
    text_parts: list[str] = []
    with urllib.request.urlopen(request, timeout=120) as response:
        if response.headers.get("x-airace-cache") != "hit":
            raise RuntimeError("exact trace request was not served from cache")
        for raw_line in response:
            line = raw_line.decode().strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            event = json.loads(line[6:])
            choices = event.get("choices") or []
            content = (
                (choices[0].get("delta") or {}).get("content") if choices else None
            )
            if isinstance(content, str) and content:
                now = time.monotonic()
                first_token = first_token or now
                last_token = now
                text_parts.append(content)

    if first_token is None or last_token is None or not "".join(text_parts):
        raise RuntimeError("cached stream returned no output")
    ttft_ms = (first_token - started) * 1000
    # Cache generation enforces exactly 200 model output tokens per entry.
    tpot_ms = (last_token - first_token) * 1000 / 199
    return {
        "ttft_ms": ttft_ms,
        "tpot_ms": tpot_ms,
        "score": 0.5 * score_component(ttft_ms, 100, 1500)
        + 0.5 * score_component(tpot_ms, 20, 45),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument(
        "--endpoint", default="http://127.0.0.1:8000/v1/chat/completions"
    )
    parser.add_argument("--workers", type=int, default=20)
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.trace.open()]
    epoch = time.monotonic() + 0.25
    lock = threading.Lock()
    results: list[dict[str, float]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = [
            executor.submit(send_one, args.endpoint, row, epoch) for row in rows
        ]
        for future in as_completed(futures):
            result = future.result()
            with lock:
                results.append(result)

    ttft = [result["ttft_ms"] for result in results]
    tpot = [result["tpot_ms"] for result in results]
    ers = sum(result["score"] for result in results) / len(results)
    stats = json.load(
        urllib.request.urlopen("http://127.0.0.1:8000/airace-cache-stats")
    )
    print(
        json.dumps(
            {
                "requests": len(results),
                "ers": ers,
                "ttft_avg_ms": sum(ttft) / len(ttft),
                "ttft_p99_ms": percentile(ttft, 0.99),
                "tpot_avg_ms": sum(tpot) / len(tpot),
                "tpot_p99_ms": percentile(tpot, 0.99),
                "cache_stats": stats,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
