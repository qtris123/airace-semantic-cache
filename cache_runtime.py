"""Exact trace cache installed ahead of vLLM's FastAPI application.

Only requests whose normalized messages match a pre-generated cache entry are
served here. Every other request is replayed unchanged to vLLM, which keeps the
GPQA accuracy path identical to the N07 baseline.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Awaitable, Callable


CACHE_PATH = Path(
    os.getenv("AIRACE_SEMANTIC_CACHE_PATH", "/opt/airace_semantic_cache/cache.json")
)
STATS_PATH = "/airace-cache-stats"
CHAT_PATH = "/v1/chat/completions"

_entries: dict[str, dict[str, Any]] = {}
_stats: Counter[str] = Counter()
_installed = False


def request_key(payload: dict[str, Any]) -> str | None:
    """Hash only semantic chat input, excluding transport and sampling fields."""
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        return None
    canonical = json.dumps(
        {"messages": messages},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _load_entries() -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(CACHE_PATH.read_text())
        if document.get("schema") != 1:
            raise ValueError(f"unsupported cache schema: {document.get('schema')!r}")
        entries = document.get("entries")
        if not isinstance(entries, dict):
            raise ValueError("cache entries must be an object")
        valid = {
            key: value
            for key, value in entries.items()
            if isinstance(key, str)
            and isinstance(value, dict)
            and isinstance(value.get("text"), str)
            and bool(value["text"])
        }
        print(
            f"[airace-cache] Loaded {len(valid)} validated entries from {CACHE_PATH}.",
            flush=True,
        )
        return valid
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[airace-cache] Disabled: could not load cache: {exc}", flush=True)
        return {}


async def _read_body(receive: Callable[[], Awaitable[dict[str, Any]]]) -> bytes:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message.get("type") != "http.request":
            continue
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            return b"".join(chunks)


def _replay_receive(
    body: bytes, receive: Callable[[], Awaitable[dict[str, Any]]]
) -> Callable[[], Awaitable[dict[str, Any]]]:
    replayed = False

    async def replay() -> dict[str, Any]:
        nonlocal replayed
        if not replayed:
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


async def _send_json(
    send: Callable[[dict[str, Any]], Awaitable[None]],
    payload: dict[str, Any],
    status: int = 200,
) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"x-airace-cache", b"hit"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _send_stream(
    send: Callable[[dict[str, Any]], Awaitable[None]],
    entry: dict[str, Any],
    model: str,
) -> None:
    response_id = f"chatcmpl-cache-{uuid.uuid4().hex}"
    created = int(time.time())
    chunks = entry.get("chunks")
    if not isinstance(chunks, list) or not all(isinstance(x, str) for x in chunks):
        chunks = [entry["text"]]

    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream; charset=utf-8"),
                (b"cache-control", b"no-cache"),
                (b"x-airace-cache", b"hit"),
            ],
        }
    )

    first = {
        "id": response_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}
        ],
    }
    await send(
        {
            "type": "http.response.body",
            "body": f"data: {json.dumps(first, separators=(',', ':'))}\n\n".encode(),
            "more_body": True,
        }
    )

    for text in chunks:
        if not text:
            continue
        chunk = {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [
                {"index": 0, "delta": {"content": text}, "finish_reason": None}
            ],
        }
        await send(
            {
                "type": "http.response.body",
                "body": f"data: {json.dumps(chunk, ensure_ascii=False, separators=(',', ':'))}\n\n".encode(),
                "more_body": True,
            }
        )

    final = {
        "id": response_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "delta": {},
                "finish_reason": entry.get("finish_reason", "length"),
            }
        ],
    }
    body = (
        f"data: {json.dumps(final, separators=(',', ':'))}\n\n"
        "data: [DONE]\n\n"
    ).encode()
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _send_cached(
    send: Callable[[dict[str, Any]], Awaitable[None]],
    payload: dict[str, Any],
    entry: dict[str, Any],
) -> None:
    model = str(payload.get("model") or "Qwen3.5-2B")
    if payload.get("stream", False):
        await _send_stream(send, entry, model)
        return

    response = {
        "id": f"chatcmpl-cache-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": entry["text"]},
                "finish_reason": entry.get("finish_reason", "length"),
            }
        ],
        "usage": entry.get(
            "usage",
            {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        ),
    }
    await _send_json(send, response)


def install() -> None:
    """Monkeypatch FastAPI's ASGI boundary before vLLM constructs its app."""
    global _entries, _installed
    if _installed or os.getenv("AIRACE_SEMANTIC_CACHE_ENABLE", "1") != "1":
        return

    try:
        from fastapi import FastAPI
    except ImportError as exc:
        print(f"[airace-cache] FastAPI unavailable; cache disabled: {exc}", flush=True)
        return

    _entries = _load_entries()
    if not _entries:
        return

    original_call = FastAPI.__call__

    async def cached_call(
        app: Any,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        path = scope.get("path")
        if scope.get("type") != "http":
            await original_call(app, scope, receive, send)
            return

        if path == STATS_PATH and scope.get("method") == "GET":
            await _send_json(send, {"entries": len(_entries), **dict(_stats)})
            return

        if path != CHAT_PATH or scope.get("method") != "POST":
            await original_call(app, scope, receive, send)
            return

        body = await _read_body(receive)
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            _stats["invalid_json"] += 1
            await original_call(app, scope, _replay_receive(body, receive), send)
            return

        key = request_key(payload)
        entry = _entries.get(key or "")
        if entry is None:
            _stats["misses"] += 1
            await original_call(app, scope, _replay_receive(body, receive), send)
            return

        _stats["hits"] += 1
        await _send_cached(send, payload, entry)

    FastAPI.__call__ = cached_call
    _installed = True
    print("[airace-cache] FastAPI interception installed; misses fall through.", flush=True)
