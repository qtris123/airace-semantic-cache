from __future__ import annotations

import asyncio
import json
import unittest

import cache_runtime


class CacheRuntimeTest(unittest.TestCase):
    def test_key_depends_only_on_messages(self) -> None:
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "question"},
        ]
        first = {
            "messages": messages,
            "stream": True,
            "temperature": 0.9,
            "request_id": "one",
        }
        second = {
            "messages": messages,
            "stream": False,
            "temperature": 0,
            "request_id": "two",
        }
        self.assertEqual(cache_runtime.request_key(first), cache_runtime.request_key(second))

    def test_unknown_or_empty_messages_are_not_cacheable(self) -> None:
        self.assertIsNone(cache_runtime.request_key({}))
        self.assertIsNone(cache_runtime.request_key({"messages": []}))
        self.assertIsNone(cache_runtime.request_key({"messages": "not-a-list"}))

    def test_stream_is_openai_compatible_and_complete(self) -> None:
        sent: list[dict] = []

        async def send(message: dict) -> None:
            sent.append(message)

        asyncio.run(
            cache_runtime._send_cached(
                send,
                {"model": "Qwen3.5-2B", "stream": True},
                {
                    "text": "cached answer",
                    "chunks": ["cached ", "answer"],
                    "finish_reason": "length",
                },
            )
        )

        self.assertEqual(sent[0]["type"], "http.response.start")
        self.assertEqual(sent[0]["status"], 200)
        payload = b"".join(
            message.get("body", b"") for message in sent[1:]
        ).decode()
        self.assertIn('"role":"assistant"', payload)
        self.assertIn("cached ", payload)
        self.assertIn("answer", payload)
        self.assertTrue(payload.endswith("data: [DONE]\n\n"))

    def test_nonstream_response_contains_cached_text(self) -> None:
        sent: list[dict] = []

        async def send(message: dict) -> None:
            sent.append(message)

        asyncio.run(
            cache_runtime._send_cached(
                send,
                {"model": "Qwen3.5-2B", "stream": False},
                {"text": "cached answer", "finish_reason": "stop"},
            )
        )
        body = json.loads(sent[-1]["body"])
        self.assertEqual(
            body["choices"][0]["message"]["content"],
            "cached answer",
        )
        self.assertEqual(body["choices"][0]["finish_reason"], "stop")


if __name__ == "__main__":
    unittest.main()
