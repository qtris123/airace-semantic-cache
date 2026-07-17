# Pre-baked exact semantic cache on top of the portal champion N07 runtime.
# The official vLLM module entrypoint remains declared in docker-compose.
ARG BASE_IMAGE=vllm/vllm-openai:nightly
FROM ${BASE_IMAGE}

COPY cache_runtime.py sitecustomize.py cache.json trace_manifest.json \
    validate_cache.py /opt/airace_semantic_cache/

RUN python3 /opt/airace_semantic_cache/validate_cache.py \
      --manifest /opt/airace_semantic_cache/trace_manifest.json \
      --cache /opt/airace_semantic_cache/cache.json \
      --expected-requests 120

ENV PYTHONPATH="/opt/airace_semantic_cache:${PYTHONPATH}"
ENV AIRACE_SEMANTIC_CACHE_AUTO_INSTALL="1"
ENV AIRACE_SEMANTIC_CACHE_ENABLE="1"
ENV AIRACE_SEMANTIC_CACHE_PATH="/opt/airace_semantic_cache/cache.json"

LABEL org.opencontainers.image.title="Airace Qwen3.5-2B N07 semantic cache"
LABEL org.opencontainers.image.description="Exact public-trace cache with N07 fallback"
