#!/usr/bin/env bash
set -euo pipefail

: "${DOCKERHUB_USER:?Set DOCKERHUB_USER to your public Docker Hub namespace}"

BASE_IMAGE="${BASE_IMAGE:-vllm/vllm-openai:nightly}"
IMAGE_TAG="${IMAGE_TAG:-${DOCKERHUB_USER}/airace-qwen35-semantic-cache:n07-v1}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

python3 "${ROOT}/validate_cache.py" \
  --manifest "${ROOT}/trace_manifest.json" \
  --cache "${ROOT}/cache.json" \
  --expected-requests 120

docker pull "${BASE_IMAGE}"
PINNED_BASE="$(docker image inspect "${BASE_IMAGE}" \
  --format '{{index .RepoDigests 0}}')"
if [[ -z "${PINNED_BASE}" || "${PINNED_BASE}" == "<no value>" ]]; then
  echo "Could not resolve an immutable digest for ${BASE_IMAGE}" >&2
  exit 1
fi

docker build \
  --build-arg "BASE_IMAGE=${PINNED_BASE}" \
  --label "airace.base-image=${PINNED_BASE}" \
  --tag "${IMAGE_TAG}" \
  "${ROOT}"

docker run --rm --entrypoint python3 \
  -e AIRACE_SEMANTIC_CACHE_AUTO_INSTALL=0 \
  "${IMAGE_TAG}" \
  /opt/airace_semantic_cache/validate_cache.py \
  --manifest /opt/airace_semantic_cache/trace_manifest.json \
  --cache /opt/airace_semantic_cache/cache.json \
  --expected-requests 120

docker push "${IMAGE_TAG}"
echo "PUSHED_IMAGE=${IMAGE_TAG}"
echo "PINNED_BASE=${PINNED_BASE}"
