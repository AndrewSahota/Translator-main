# Streaming Translation Architecture

## Objectives
- Minimize peak memory footprint by translating and applying chunks as soon as they are produced.
- Avoid duplicating chunk collections and translation maps when handling large documents.
- Maintain deterministic ordering, glossary fidelity, and compatibility with persistence enhancements.

## Streaming Flow Overview
1. Pipeline loads the source document via DocxLoader and resolves output paths.
2. Pipeline asks DocxChunker for a streaming iterator that yields each rewritable Chunk together with its target paragraph reference.
3. For each yielded chunk the Translation service decides whether the chunk is translatable, invokes the translator, and receives a single translated string.
4. Immediately after a translation succeeds the pipeline forwards the chunk, paragraph, and translated text to DocxRewriter for in-place mutation.
5. Optional persistence hooks flush progress to a sidecar manifest before advancing to the next chunk.
6. After the iterator is exhausted the pipeline performs any final persistence (e.g., save_document) and closes resources.

## Key Component Updates

### DocxChunker
- Introduce stream_chunk_targets(document, *, include_non_translatable=False) that yields (chunk, paragraph) pairs without materializing the full manifest.
- Refactor chunk generation so ParagraphElement handling can emit chunks lazily; reuse builders for tables and metadata only when necessary.
- Provide lightweight ChunkTarget record containing chunk_id, chunk_type, metadata, and paragraph handle to reduce repeated tuple allocations.
- Preserve existing chunk_with_manifest interface for callers that still require bulk manifests.

### ChunkTranslationService
- Add translate_document_stream(document, glossary=None, *, observers=None) that consumes the streaming chunk iterator.
- For each chunk invoke translator.translate_chunk_with_retry, yielding TranslationResult as soon as it becomes available.
- Expose optional callbacks/observers for persistence so the pipeline can hook into progress events without central state.
- Maintain existing translate_document behavior by wrapping the streaming variant and buffering results for legacy callers.

### GptTranslator
- Guarantee translate_chunk_with_retry remains the unit operation; new translate_stream helper can iterate over chunk generators and yield results while reusing existing retry logic.
- Ensure translator.is_translatable is consulted before scheduling work to skip non-rewritable chunks early.
- Allow dependency injection of backpressure controls (rate limiter, circuit breaker) so streaming calls cooperate with concurrency plan.

### DocxRewriter
- Provide apply_translation(chunk, paragraph, translated_text) for single-chunk writes while retaining apply_translations for compatibility.
- Handle table cell and split-paragraph metadata so partial chunk updates remain consistent.
- Ensure paragraph mutation strips previous runs when necessary to avoid residual text.

### TranslationPipeline
- Extend run() to choose streaming or legacy mode based on configuration/CLI flags.
- In streaming mode reuse a single iterator from chunker, push translated chunks directly through rewriter, and collect minimal bookkeeping (counts, errors).
- Hook manifest persistence callbacks to capture incremental progress and support resume semantics.
- Maintain logging parity while removing large translation map allocations.

## Streaming Control Flow

```mermaid
flowchart LR
    Loader -->|DocxLoader.load_document| Pipeline
    Pipeline -->|stream_chunk_targets| Chunker
    Chunker -->|ChunkTarget| Pipeline
    Pipeline -->|translate_chunk_with_retry| Translator
    Translator -->|TranslationResult| Pipeline
    Pipeline -->|apply_translation| Rewriter
    Pipeline -->|record_progress| Sidecar
    Rewriter -->|mutated doc| Pipeline
    Pipeline -->|save_document| Persistence
```

The flowchart illustrates that Pipeline becomes the coordinator, pulling one chunk at a time from DocxChunker, invoking GptTranslator, and pushing results immediately into DocxRewriter while persisting progress.
## Translation Service Updates

### ChunkTranslationService Streaming API
- Introduce ``translate_document_stream`` that accepts an iterator of chunk targets (``Iterable[ChunkTarget]``) and yields ``TranslationResult`` instances as soon as they are available.
- Filter non-translatable chunks before issuing translation requests to conserve rate limiter capacity.
- Accept optional observer callbacks (``on_chunk_started``, ``on_chunk_completed``, ``on_chunk_failed``) allowing the orchestrator to update manifests or logs without retaining full translation state.
- Provide a compatibility shim so existing ``translate_document`` gathers streamed results into an ordered dict; mark full-buffer mode as deprecated once streaming stabilizes.

### GptTranslator Incremental Execution
- Expose ``translate_chunk_with_retry`` as the core building block while adding ``translate_stream`` to iterate over chunk targets cooperatively with the service.
- Ensure retries surface granular telemetry (attempt count, latency) so observers can persist per-chunk metadata.
- Support cooperative cancellation: propagate ``asyncio.CancelledError`` (when adopted) or a sentinel exception so the pipeline can abort gracefully without corrupting sidecar state.
- Share a single OpenAI client instance across streamed calls, deferring backoff and rate limiting to the worker loop.

## Pipeline and Rewriter Adjustments

### TranslationPipeline Responsibilities
- Gate streaming mode behind a configuration flag (e.g., ``settings.streaming_enabled``) and corresponding CLI switch.
- Resolve output/manifest paths before starting translation; initialize sidecar with chunk metadata (status=pending).
- Pull chunk targets from the chunker, invoke the streaming translation service, and after each translation:
  1. Apply text via the rewriter.
  2. Persist manifest updates atomically.
  3. Emit structured log events for monitoring.
- On transient failures, capture partial progress and bubble the exception so callers can resume with the existing manifest.

### DocxRewriter Enhancements
- Add ``apply_translation`` that takes a ``ChunkTarget`` and translated string, preserving formatting nuances (runs, numbering, tables).
- Ensure table-cell translations respect cell merges and nested paragraphs; consider updating python-docx runs instead of overwriting entire paragraph text when styling must be retained.
- Allow idempotent reapplication by comparing current text with translation and skipping when identical, reducing redundant rewrites during resume flows.

## Testing and Migration Strategy

### Unit Tests
- Validate streaming service observers receive the correct lifecycle callbacks and that non-translatable chunks are skipped.
- Cover rewriter single-chunk updates, including tables, headers, and split paragraphs, asserting formatting integrity.
- Exercise manifest writer atomicity and idempotent resume behavior.

### Integration Tests
- Extend fake OpenAI client to stream deterministic payloads; simulate transient failures to confirm retries update manifests correctly.
- Run pipeline in streaming mode on sample DOCX ensuring memory footprint remains bounded (use profiling hooks or mock observer counters).

### CLI and Backward Compatibility
- Add CLI tests verifying the new ``--stream`` (or equivalent) flag toggles streaming mode and that legacy mode continues to buffer translations.
- Document migration guidance: streaming mode optional by default, with feature flag promoting gradual adoption.