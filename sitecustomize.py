"""Python startup hook for the pre-baked Airace semantic cache."""

import os
from pathlib import Path


def _is_official_api_process() -> bool:
    try:
        command = Path("/proc/self/cmdline").read_bytes()
    except OSError:
        return False
    return b"vllm.entrypoints.openai.api_server" in command


if (
    os.getenv("AIRACE_SEMANTIC_CACHE_AUTO_INSTALL") == "1"
    and _is_official_api_process()
):
    try:
        from cache_runtime import install

        install()
    except Exception as exc:
        # Cache failures must never prevent the official vLLM server from starting.
        print(
            f"[airace-cache] Startup hook failed; continuing with vLLM: {exc}",
            flush=True,
        )
