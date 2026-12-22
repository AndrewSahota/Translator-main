# Translation Pipeline Throughput and Resilience Enhancements

## 1. Purpose and Scope
This document specifies the design changes required to improve throughput, resilience, and recoverability of the DOCX translation pipeline while remaining compatible with the existing codebase. Enhancements focus on [`GptTranslator.translate_chunks()`](src/translation/translator.py:74) and surrounding orchestration in [`TranslationPipeline.run()`](src/pipeline/orchestrator.py:45), configuration in [`TranslationSettings`](src/config/settings.py:14), and CLI entry points in [`cli.py`](src/cli.py:29). The design assumes OpenAI gpt-4o-mini service limits of 60 requests per minute (RPM) with four parallel workers and retry latency budgets of up to 30 additional seconds per chunk.

## 2. Current Behavior Summary
- [`GptTranslator.translate_chunks()`](src/translation/translator.py:74) processes chunks sequentially, invoking `translate_chunk_with_retry` for each chunk. Retries use exponential backoff with doubling sleep and a global retry cap (`max_retries`, `retry_backoff_seconds`).
- [`ChunkTranslationService.translate_document()`](src/translation/translator.py:230) extracts all chunks, calls the translator, then applies results in order.
- [`TranslationPipeline.run()`](src/pipeline/orchestrator.py:45) invokes chunk extraction, translation, and persistence synchronously.
- Configuration, CLI, and logging do not expose concurrency or rate limiting controls; resilience relies on sequential retries only.
- Tests cover prompt construction and failure on invalid JSON but not concurrent or persistent behavior.

These constraints limit throughput and fail fast when a long-running translation terminates mid-run.

## 3. Design Goals
1. Increase sustained throughput within vendor quotas (4 workers, 60 RPM) without violating ordering or glossary integrity.
2. Introduce adaptive rate limiting with jittered backoff and circuit breaker protections against upstream instability.
3. Persist intermediate translations to enable resumable pipelines and reduce duplicate API calls.
4. Keep CLI and settings backward compatible with sensible defaults.
5. Provide a testing strategy spanning unit, integration, and end-to-end coverage.

## 4. Proposed Architecture

### 4.1 Concurrency and Batching Strategy
Introduce an asynchronous worker pool around `translate_chunks` that preserves deterministic output ordering.

```mermaid
flowchart LR
    Input[Chunks from chunker] --> Queue[Bounded async queue]
    Queue --> Worker1[Worker 1]
    Queue --> Worker2[Worker 2]
    Queue --> Worker3[Worker 3]
    Queue --> Worker4[Worker 4]
    Worker1 --> Collector[Result collector]
    Worker2 --> Collector
    Worker3 --> Collector
    Worker4 --> Collector
    Collector --> Persister[Sidecar writer]
    Collector --> Rewriter[Docx rewrite]
```

#### Components
- **AsyncChunkQueue**: Bounded `asyncio.Queue` (capacity configurable; default 2× worker count).
- **TranslationWorker**: Coroutine consuming tasks, performing rate-limited requests through `translate_chunk_with_retry`.
- **ResultCollector**: Aggregates completed translations, maintaining order via `ChunkSequenceIndex` (stores results keyed by original ordinal; flushes sequentially).
- **BatchScheduler**: Optional grouping of chunks into micro-batches (default batch size 1 to preserve current behavior); enables future `responses.create` streaming with multi-input payloads.
- **FailureHandler**: Receives worker exceptions, applies retry orchestration (delegates to adaptive rate limiter), and triggers circuit breaker transitions.

#### Interfaces (illustrative Python signatures)
```python
class AsyncTranslator:
    async def translate_chunks_async(
        self,
        chunks: Sequence[Chunk],
        glossary: Optional[Mapping[str, str]],
    ) -> Dict[str, str]: ...

class TranslationWorker(Protocol):
    async def run(self) -> None: ...

@dataclass
class TranslationTask:
    ordinal: int
    chunk: Chunk
    glossary: Optional[Mapping[str, str]]
```

#### Coordination Flow
1. `translate_chunks` becomes a synchronous façade that spins an event loop (or uses `asyncio.run`) calling `translate_chunks_async`.
2. Tasks are enqueued with ordinal metadata to preserve order.
3. Workers await rate limiter tokens, translate the chunk (calling updated retry logic), and push results to the collector.
4. Collector writes completed translations to the sidecar immediately (see Section 4.3) and stores in-memory mapping for final aggregation.
5. When all tasks complete (queue drained, workers joined), results are returned in original order.

#### Ordering Guarantees and Glossary Handling
- Glossary mapping remains read-only and shared across workers.
- Collector flushes results in ordinal order, ensuring downstream rewriting uses deterministic translations.
- Non-translatable chunks are filtered before task creation to avoid wasted worker slots.

#### Error Propagation
- Worker exceptions (non-recoverable `TranslationError`) mark the job failed. Collector flushes partial results already persisted; orchestrator decides whether to resume.
- Circuit breaker (Section 4.2) prevents workers from hammering the API during outages.

### 4.2 Adaptive Rate Limiting and Resilience
Combine a token bucket with jittered exponential backoff and a metrics-driven circuit breaker.

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: consecutive_failures >= threshold or latency_spike
    Open --> HalfOpen: cooldown_elapsed
    HalfOpen --> Closed: probe_success
    HalfOpen --> Open: probe_failure
```

#### Token Bucket
- Capacity: 60 tokens (RPM limit) with 1 token replenished per second.
- Workers request a token before making a GPT call; token acquisition is awaited (asynchronous).
- Overdraft protection prevents bursts beyond 60 RPM while allowing short bursts (e.g., 4 tokens consumed quickly, replenished gradually).

#### Backoff with Jitter
- On transient errors (`TransientTranslationError` or HTTP 429/5xx), apply exponential backoff with full jitter:
  - Base delay: `retry_backoff_seconds`.
  - `delay = random.uniform(0, min(max_delay, base * 2 ** attempt))`.
- Backoff interacts with token bucket; worker waits for max(backoff_delay, token_availability).

#### Circuit Breaker
- Track rolling window metrics (per translator instance): consecutive failures, mean latency, rate-limit responses.
- Transitions:
  - **Closed → Open** when consecutive transient failures exceed threshold (default 5), or when observed 95th percentile latency exceeds configured threshold and failure rate > 50% of last 20 calls.
  - **Open** state rejects new tasks immediately (fast-fail) and records outage start.
  - **Half-open** after configurable cooldown (default 15 seconds). Allow `probe_count` (default 2) trial translations. Success closes breaker; failure reopens.
- Integration: `TranslationWorker` checks breaker status before requesting new tasks; if breaker open, tasks remain queued until half-open, avoiding unnecessary retries.

#### Telemetry Hooks
- Emit structured logs via [`src/utils/logging.get_logger`](src/utils/logging.py:8); include breaker state transitions, token consumption, and retry attempts.
- Optionally expose counters/histograms through pluggable metrics (future extension).

### 4.3 Persistence Layer with JSON Sidecar
Persist incremental translation progress enabling resume-on-failure semantics.

#### Artifacts
- **Document Manifest**: `<output_basename>.translation-manifest.json`
- **Chunk Records**: Stored within the manifest under `"chunks"` keyed by chunk ID.
- **Optional Snapshot Directory**: `<output_basename>.chunks/` containing per-chunk JSON (optional; manifest alone may suffice if size manageable).

#### Manifest Schema (example)
```json
{
  "document_id": "2024-09-24T12:00:00Z:input.docx",
  "source_path": "input.docx",
  "target_path": "output_translated.docx",
  "translator_settings": {
    "model": "gpt-5.0-translation",
    "worker_count": 4,
    "rpm_limit": 60
  },
  "chunks": {
    "body.paragraph[0]": {
      "ordinal": 0,
      "status": "translated",
      "attempts": 1,
      "translation": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ",
      "checksum": "sha256:...",
      "completed_at": "2024-09-24T12:05:01Z"
    },
    "body.paragraph[1]": {
      "ordinal": 1,
      "status": "pending",
      "attempts": 0
    }
  },
  "metadata": {
    "created_at": "2024-09-24T12:00:00Z",
    "updated_at": "2024-09-24T12:05:01Z",
    "version": 1
  }
}
```

#### Lifecycle
1. Manifest created before translation begins with all translatable chunk IDs marked `"pending"`.
2. After each successful translation, collector writes result, attempts count, checksum (hash of translation text), and timestamp.
3. On recoverable failure, manifest marks chunk `"failed"` with error metadata, enabling targeted retries.
4. Resume mode (CLI flag `--resume-sidecar`): load manifest, skip chunks marked translated with matching checksum; requeue pending or failed chunks only.
5. Upon successful completion, manifest status updates to `"complete"`; optional cleanup step retains manifest for audit or moves to archive.

#### Failure Recovery Logic
- Restarting pipeline with same input checks for existing manifest; verifies compatibility (settings hash). If incompatible, require confirmation or new run.
- If circuit breaker triggered and run aborted, manifest contains partial results; resume reuses translations without repeating API calls.
- Ensure concurrent updates use atomic file writes (write to temp file then replace) to avoid corruption.

### 4.4 Integration Touchpoints
| Component | Changes |
| --- | --- |
| [`GptTranslator.translate_chunks()`](src/translation/translator.py:74) | Introduce asynchronous worker orchestration. Provide synchronous wrapper maintaining public signature. Expose new hooks for rate limiter and sidecar writer. |
| [`ChunkTranslationService`](src/translation/translator.py:222) | Accept `resume_state` and pass through glossary + manifest context. Provide method to return manifest summary for logging. |
| [`TranslationPipeline.run()`](src/pipeline/orchestrator.py:45) | Load or initialize manifest, handle resume flag, pass resolved paths to translator, flush manifest on completion, handle partial completion errors. |
| [`TranslationSettings`](src/config/settings.py:14) | Add fields: `worker_count` (default 4), `rpm_limit` (default 60), `queue_maxsize` (default 8), `circuit_breaker_threshold`, `circuit_breaker_cooldown_seconds`, `probe_attempts`, `max_retry_jitter_seconds`, `sidecar_directory`. |
| [`cli.py`](src/cli.py:29) | Add options: `--workers`, `--rpm-limit`, `--resume-sidecar`, `--sidecar-dir`, `--circuit-breaker-threshold`, `--max-jitter`. Default to settings values; update `build_pipeline()` to pass parsed overrides. |
| Logging utilities | Ensure structured logging can ingest additional context (e.g., `logger.bind` semantics or use `extra` dict). Consider optional integration with metrics backend. |
| Testing fixtures | Extend stubs/fakes to support async flows and persistence (see Section 5). |
| Documentation | Update README to describe resume feature, concurrency defaults, and new CLI flags. |

### 4.5 Configuration Defaults and Validation
| Setting | Default | Notes |
| --- | --- | --- |
| `worker_count` | 4 | Must be >=1 and <= queue size. |
| `rpm_limit` | 60 | Must be positive; token bucket uses this to compute refill rate. |
| `queue_maxsize` | `worker_count * 2` | Prevents unbounded memory growth. |
| `circuit_breaker_threshold` | 5 consecutive failures | Combine with latency spike detection. |
| `circuit_breaker_cooldown_seconds` | 15 | Determines open-state duration. |
| `probe_attempts` | 2 | Half-open state probes before closing breaker. |
| `max_retry_jitter_seconds` | 30 | Caps random jitter to align with tolerance. |
| `sidecar_directory` | alongside output document | May be overridden via CLI. |

Validation occurs in `TranslationSettings` using Pydantic validators; CLI should fail fast for invalid combinations.

## 5. Testing Strategy

### 5.1 Unit Tests
- **Rate limiter**: deterministic tests for token bucket depletion/replenishment, jittered delay boundaries, circuit breaker transitions (mock time).
- **Worker coordination**: use async test harness (e.g., `pytest.mark.asyncio`) to validate ordering, queue backpressure, non-translatable filtering.
- **Persistence**: manifest writer/reader verifies idempotent writes, resume logic, checksum validation.

### 5.2 Integration Tests
- **Async translator**: replace OpenAI client with deterministic fake (extend `FakeOpenAIClient` in [`tests/test_translation_service.py`](tests/test_translation_service.py:74)) to simulate success, transient failures, and rate limit responses.
- **Resume workflow**: run translation twice with partial failure, confirm second run skips completed chunks and finishes.
- **Circuit breaker**: simulate repeated transient errors to force open state, ensure workers pause and resume after cooldown.

### 5.3 End-to-End Tests
- CLI-driven test using sample DOCX:
  1. First run with injected failure midstream, inspect manifest, ensure process exits with partial completion warning.
  2. Second run with `--resume-sidecar` completes translation and rewrites DOCX.
- Performance smoke test (optional) verifying pipeline respects 60 RPM limit with 4 workers (use synthetic stub to measure queue dynamics).

### 5.4 Tooling and Observability
- Add structured logging assertions (capture logs) to confirm breaker transitions and resume actions.
- Provide helper utilities for time mocking to avoid real sleeps in retry tests.

## 6. Assumptions, Dependencies, and Open Questions

### 6.1 Assumptions
- `asyncio` is acceptable for concurrency; environment runs Python 3.11+.
- OpenAI client (`openai>=1.0.0`) supports concurrent `responses.create` calls with shared `OpenAI` instance.
- File system allows atomic renames for manifest updates.
- Glossary size fits in memory and can be shared across workers without synchronization.

### 6.2 Dependencies
- Potential addition of `aiolimiter` or internal implementation; evaluate licensing before adoption.
- May require `tenacity`-style utilities for retries if reuse is desired (optional).
- Test suite will rely on `pytest-asyncio`.

### 6.3 Open Questions
1. Should manifest cleanup be automatic or opt-in (retain for audit)?
2. What telemetry backend (if any) should receive rate limiter metrics?
3. Are there regulatory or security constraints on persisting translations to disk (encryption at rest)?
4. Should glossary updates during long runs be supported (currently read-only snapshot)?
5. Is there appetite to support batch requests of multiple chunks per API call if the upstream model allows it? (Design leaves hooks via `BatchScheduler`.)

## 7. Implementation Plan Summary
1. Implement rate limiter and circuit breaker primitives with unit tests.
2. Refactor `GptTranslator` to expose async path and integrate limiter.
3. Introduce manifest writer/reader and CLI flags for resume/persistence.
4. Update orchestrator to orchestrate manifests and resume semantics.
5. Extend tests across unit, integration, and CLI end-to-end coverage.
6. Update documentation and release notes.

## 8. Conclusion
The proposed design introduces cooperative concurrency, adaptive rate limiting, and durable progress tracking while maintaining deterministic outcomes and compatibility with current CLI usage. By layering persistence and resilience safeguards, the pipeline can handle longer documents within service quotas and recover gracefully from upstream interruptions.