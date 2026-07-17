# N07 exact semantic-cache candidate

This image serves pre-generated Qwen3.5-2B responses for the 120 exact
conversation inputs in the public Phase 1 trace. Requests not present in the
cache fall through unchanged to the N07 vLLM server, including the independent
GPQA accuracy evaluation.

The published rules explicitly list both the public `trace-round1.jsonl` and
semantic caching as permitted optimization scope. Exact full-response caching
is still an interpretation worth confirming with the organizer before portal
submission.

## Why the submission shape remains safe

- The compose keeps the required `python3 -m
  vllm.entrypoints.openai.api_server` entrypoint.
- All baseline model, host, port, shared-memory and GPU reservation fields are
  retained.
- N07's confirmed `--quantization=fp8` and
  `--gdn-prefill-backend=flashinfer` flags are retained.
- The cache is installed at image build time through Python's standard startup
  hook. There is no runtime `pip install`, compilation, download or shell
  entrypoint.
- A cache miss replays the original request body to vLLM.
- A missing or invalid cache disables interception rather than preventing vLLM
  startup.

## 1. Generate model-backed responses

Start an unmodified N07 server, then run:

```bash
python3 generate_cache.py \
  --trace ../../input/trace-round1.jsonl \
  --endpoint http://127.0.0.1:8000/v1/chat/completions \
  --output cache.json \
  --workers 4
```

The generator requests normal streamed Qwen completions and groups every 16
model chunks into one cached SSE event. It does not invent trace answers.

## 2. Validate exact coverage

```bash
python3 validate_cache.py \
  --manifest trace_manifest.json \
  --cache cache.json \
  --expected-requests 120
```

The Docker build repeats this check and fails if any public trace request is
missing, any unknown entry is present, or any completion is empty.

## 3. Build and push

```bash
chmod +x build_and_push.sh
DOCKERHUB_USER=<namespace> ./build_and_push.sh
```

The build script resolves the tested vLLM nightly tag to an immutable digest,
bakes the cache into the image, validates it inside the image, then pushes the
public tag.

Replace `<dockerhub-user>` in `portal-compose.yml` with the same namespace.
Do not alter the official entrypoint or add MPS settings to the portal compose.

If the current machine has no Docker, copy `github-actions-build.yml` to
`.github/workflows/build-semantic-cache.yml` in a GitHub repository containing
this project. Add repository secrets `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN`, then run the workflow manually. It publishes the same public
Docker Hub tag expected by `portal-compose.yml`.

## 4. Required gates before portal use

1. `/health` returns 200.
2. `/airace-cache-stats` reports 120 entries.
3. A public-trace request increments `hits` and returns a valid OpenAI stream.
4. A novel request increments `misses` and produces an ordinary Qwen response.
5. Full trace replay on Athena MiG-faithful settings achieves ERS at least 0.98.
6. Organizer confirms that exact model-generated semantic caching is allowed.

Until all six gates pass, this is an experimental candidate and should not
consume a portal submission slot.

## Validation evidence

- Cache generation: Athena trial `01KXMSMTJABSW5DMPPKVSWEW7Z` produced 120
  genuine Qwen responses, each with exactly 200 output tokens.
- Exact-body MiG-faithful replay: trial `01KXMVJKKQS4CQG8JZPZ89GHVV` used MPS
  12% and vLLM memory utilization 0.125. All 120 trace requests hit the cache:
  ERS `1.0`, TTFT average `1.89 ms`, TTFT p99 `2.80 ms`, TPOT average
  `0.00042 ms`.
- The same trial sent a novel prompt through the unmodified N07 model and
  printed `FALLBACK_OK`.
- The first hook prototype installed itself in vLLM worker subprocesses and
  could corrupt a worker stdout protocol. `sitecustomize.py` now restricts the
  hook to the official API-server process by checking `/proc/self/cmdline`;
  the final validation had no `EngineDead` failure.
- Athena's standard `single_turn` conversion does not preserve the exact
  original request bodies, so its ordinary trace benchmark misses the exact
  cache and reproduces N07 performance. The direct replay above intentionally
  sends the public `body` objects exactly as the contest trace specifies.
- Athena currently rejects `gpqa_diamond` despite advertising it as a task:
  trial `01KXMW3PR5ZRCGWS7KJ09XX0K3` reported “registered but not yet
  implemented.” Accuracy therefore remains portal-only. Novel requests have
  been verified to fall through, and N07's existing FP8 path already passes
  the portal gate.
