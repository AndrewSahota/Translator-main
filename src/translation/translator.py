"""GPT-powered translation client and orchestration services."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from docx.document import Document as DocxDocument

from src.config import TranslationSettings
from src.chunking.docx_chunker import DocxChunker
from src.models.chunk import Chunk, ChunkType
from src.translation.prompt_builder import PromptBuilder
from src.translation.rate_limiter import (
    RateLimitManager,
    Priority,
    RateLimitError,
    CircuitBreakerError,
    QueueFullError
)
from src.utils.logging import get_logger

try:
    from openai import OpenAI
    from openai import APIError as OpenAIError
    from openai import RateLimitError as OpenAIRateLimitError
except ImportError as exc:  # pragma: no cover - library should be installed via pyproject
    raise RuntimeError("openai package is required for GPT translation support") from exc

# Import TranslationCache for cache-aware processing
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from src.translation.translation_cache import TranslationCache

logger = get_logger(__name__)


class TranslationError(RuntimeError):
    """Raised when a GPT translation attempt fails irrecoverably."""

    def __init__(self, message: str, *, attempts: Optional[int] = None) -> None:
        super().__init__(message)
        self.attempts = attempts


class TransientTranslationError(TranslationError):
    """Raised for temporary GPT failures that may succeed on a retry."""


class NonTranslatableChunkError(TranslationError):
    """Raised when a chunk should not be translated via GPT."""


@dataclass
class TranslationResult:
    """Typed representation of a GPT translation payload."""

    chunk_id: str
    translation: str


class GptTranslator:
    """Translator implementation backed by GPT-5 via the OpenAI Responses API.

    The translator issues requests per chunk with comprehensive rate limiting protection.
    It expects the model to respond with a JSON payload conforming to ``TranslationResult``.
    Requests use the OpenAI ``responses.create`` API which is part of the ``openai>=1.0.0`` client.
    Rate limiting includes token bucket limiting, request queuing, and circuit breaker patterns.
    """

    def __init__(
        self,
        *,
        settings: Optional[TranslationSettings] = None,
        prompt_builder: Optional[PromptBuilder] = None,
        client: Optional[OpenAI] = None,
        rate_limit_manager: Optional[RateLimitManager] = None,
    ) -> None:
        self._settings = settings or TranslationSettings()
        self._prompt_builder = prompt_builder or PromptBuilder()
        
        # Validate API key for non-test scenarios
        if client is None and self._settings.openai_api_key is None:
            raise ValueError("OpenAI API key is required but not provided in settings")
            
        self._client = client or OpenAI(api_key=self._settings.openai_api_key or "test-key")
        self._rate_limit_manager = rate_limit_manager or RateLimitManager(self._settings)
        self._logger = get_logger(self.__class__.__name__)
        
        # Log rate limiting status
        if self._rate_limit_manager.is_healthy():
            self._logger.info("Rate limiting initialized and healthy")
        else:
            self._logger.warning("Rate limiting initialized but circuit breaker is open")

    def translate_chunks(
        self,
        chunks: Sequence[Chunk],
        glossary: Optional[Mapping[str, str]] = None,
        *,
        translation_cache: Optional["TranslationCache"] = None,
        input_file_path: Optional[str] = None,
        input_file_hash: Optional[str] = None,
        progress_callback: Optional[callable] = None,
    ) -> Dict[str, str]:
        """Translate the supplied chunks, returning a mapping of chunk_id → translation.

        Args:
            chunks: Ordered collection of extracted chunks to translate sequentially.
            glossary: Optional glossary of English phrases to forced Punjabi translations.
            translation_cache: Optional cache for storing translations and creating checkpoints.
            input_file_path: Path to input file for checkpoint creation.
            input_file_hash: Hash of input file for checkpoint integrity.
            progress_callback: Optional callback function for progress updates.

        Returns:
            Mapping of chunk IDs to translated text.
        """
        results: Dict[str, str] = {}
        cache_hits = 0
        new_translations = 0
        skipped_chunks = 0
        lock = threading.Lock()        # guards results, counters, cache & checkpoint writes
        completed_count = [0]          # mutable int inside a list for closure use

        # Set total chunks in cache if provided
        if translation_cache:
            translation_cache.set_total_chunks(len(chunks))

        # Separate already-cached chunks from those that need translation
        chunks_to_translate: List = []
        if translation_cache:
            for chunk in chunks:
                if translation_cache.is_chunk_completed(chunk.id):
                    cached = translation_cache.get_translation(chunk.id)
                    if cached and cached.get("translation"):
                        results[chunk.id] = cached["translation"]
                        cache_hits += 1
                        skipped_chunks += 1
                    else:
                        chunks_to_translate.append(chunk)
                else:
                    chunks_to_translate.append(chunk)
        else:
            chunks_to_translate = list(chunks)

        # Display translation start info
        if skipped_chunks > 0:
            print(f"\n🔄 Resuming Translation Process")
            print(f"   ✅ Skipping {skipped_chunks:,} completed chunks (cached)")
            print(f"   🔄 Processing {len(chunks_to_translate):,} remaining chunks")
        else:
            print(f"\n⚡ Starting Translation Process")
            print(f"   📊 Total chunks to translate: {len(chunks_to_translate):,}")

        max_workers = getattr(self._settings, 'max_parallel_chunks', 8)
        if glossary:
            print(f"   📖 Using glossary ({len(glossary)} terms, filtered per chunk)")
        print(f"   ⚡ Parallel workers: {max_workers}")

        if not chunks_to_translate:
            print("   🎉 All chunks already translated!")
            return results

        print()  # blank line before progress

        # ── Parallel translation via ThreadPoolExecutor ──────────────────────
        # The RateLimitManager is already thread-safe (RLock internally).
        # The OpenAI client is safe for concurrent use.
        # We protect shared mutable state with `lock`.

        def _translate_one(chunk):
            """Worker: translate a single chunk and return (chunk, result, attempts)."""
            result, attempts = self.translate_chunk_with_retry(chunk, glossary)
            return chunk, result, attempts

        failed_chunks: List = []  # chunks whose futures raised exceptions

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_chunk = {
                executor.submit(_translate_one, chunk): chunk
                for chunk in chunks_to_translate
            }

            for future in as_completed(future_to_chunk):
                chunk = future_to_chunk[future]
                try:
                    _, translation_result, attempts = future.result()
                except Exception as exc:
                    self._logger.error(
                        "Chunk %s failed in parallel phase: %s — will retry sequentially",
                        chunk.id, exc
                    )
                    failed_chunks.append(chunk)
                    continue

                if translation_result is None:
                    continue

                with lock:
                    results[translation_result.chunk_id] = translation_result.translation
                    new_translations += 1
                    completed_count[0] += 1

                    # Cache & optional checkpoint
                    if translation_cache:
                        translation_cache.add_translation(
                            chunk.id,
                            {
                                "translation": translation_result.translation,
                                "tokens_used": self._estimate_tokens(chunk.text or ""),
                                "retry_count": max(0, attempts - 1),
                            },
                        )
                        if (
                            translation_cache.should_create_checkpoint()
                            and input_file_path
                            and input_file_hash
                        ):
                            ckpt_id = translation_cache.create_checkpoint(
                                input_file_path, input_file_hash, glossary_path=None
                            )
                            if ckpt_id:
                                info = translation_cache.get_progress_info()
                                print(
                                    f"\n💾 Checkpoint saved: {ckpt_id[:8]}… "
                                    f"({info['progress_percentage']:.1f}% complete)"
                                )

                    # Progress callback
                    if progress_callback:
                        total_done = cache_hits + completed_count[0]
                        progress_callback(total_done, len(chunks), False)

        # ── Sequential retry pass for any chunks that failed in parallel ─────
        if failed_chunks:
            print(f"\n🔁 Retrying {len(failed_chunks)} failed chunk(s) sequentially…")
            retry_ok = 0
            for chunk in failed_chunks:
                time.sleep(2)  # brief pause to let any rate-limit windows reset
                try:
                    translation_result, attempts = self.translate_chunk_with_retry(chunk, glossary)
                except Exception as exc:
                    self._logger.error("Chunk %s failed on sequential retry: %s", chunk.id, exc)
                    continue

                if translation_result is None:
                    continue

                results[translation_result.chunk_id] = translation_result.translation
                retry_ok += 1
                new_translations += 1

                if translation_cache:
                    translation_cache.add_translation(
                        chunk.id,
                        {
                            "translation": translation_result.translation,
                            "tokens_used": self._estimate_tokens(chunk.text or ""),
                            "retry_count": attempts,
                        },
                    )

            still_failed = len(failed_chunks) - retry_ok
            if retry_ok:
                print(f"   ✅ Recovered {retry_ok} chunk(s) on retry")
            if still_failed:
                print(f"   ⚠️  {still_failed} chunk(s) could not be translated after retry")

        # Final progress tick
        if progress_callback:
            progress_callback(len(chunks), len(chunks), False)

        print(f"\n✅ Translation Complete!")
        print(f"   📊 Statistics:")
        print(f"      • Cached (skipped):  {cache_hits:,}")
        print(f"      • New translations:  {new_translations:,}")
        print(f"      • Total processed:   {len(results):,}")
        if translation_cache:
            info = translation_cache.get_progress_info()
            print(f"      • Cache entries:     {info['cache_size']:,}")

        return results

    def translate_chunk_with_retry(
        self,
        chunk: Chunk,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> Tuple[Optional[TranslationResult], int]:
        """Translate a single chunk with retry/backoff semantics and rate limiting."""
        if not self.is_translatable(chunk):
            self._logger.info(
                "Chunk %s identified as non-translatable; skipping GPT request.",
                chunk.id,
            )
            return None, 0

        attempt = 0
        backoff = self._settings.retry_backoff_seconds
        last_exc: Optional[Exception] = None
        json_parse_failures = 0

        while attempt < self._settings.max_retries:
            attempt += 1
            try:
                translation = self.translate_chunk(chunk, glossary)
                
                # Log success if we had previous JSON parse failures
                if json_parse_failures > 0:
                    self._logger.info(
                        "Successfully translated chunk %s after %d JSON parsing failures",
                        chunk.id, json_parse_failures
                    )
                
                return translation, attempt
            except NonTranslatableChunkError:
                self._logger.info(
                    "Chunk %s marked non-translatable by translator; skipping.",
                    chunk.id,
                )
                return None, attempt
            except TranslationError as exc:
                # Check if this is a JSON parsing error specifically
                if "Invalid JSON translation payload" in str(exc):
                    json_parse_failures += 1
                    last_exc = exc
                    
                    # For JSON parsing errors, increase backoff and log detailed info
                    self._logger.warning(
                        "JSON parsing failed for chunk %s (attempt %d/%d, JSON failures: %d): %s",
                        chunk.id, attempt, self._settings.max_retries, json_parse_failures, exc
                    )
                    
                    if attempt >= self._settings.max_retries:
                        break
                    
                    # Longer backoff for JSON parsing issues (likely API-side problems)
                    json_backoff = min(backoff * (1 + json_parse_failures), 120)  # Scale with failures
                    self._logger.info(
                        "Waiting %d seconds before retry due to JSON parsing error",
                        int(json_backoff)
                    )
                    time.sleep(json_backoff)
                    backoff = min(backoff * 2, 60)
                else:
                    # Non-JSON parsing TranslationError - don't retry
                    if getattr(exc, "attempts", None) is None:
                        exc.attempts = attempt
                    raise
            except (TransientTranslationError, RateLimitError, CircuitBreakerError, QueueFullError) as exc:
                last_exc = exc
                self._logger.warning(
                    "Translation attempt %d for chunk %s failed: %s",
                    attempt,
                    chunk.id,
                    exc,
                )
                if attempt >= self._settings.max_retries:
                    break
                
                # Standard backoff for all retry-able errors
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)  # Cap backoff at 60 seconds

        raise TranslationError(
            f"Failed to translate chunk {chunk.id} after {attempt} attempts "
            f"(JSON parse failures: {json_parse_failures})",
            attempts=attempt,
        ) from last_exc

    def translate_chunk(
        self,
        chunk: Chunk,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> TranslationResult:
        """Translate a single chunk without retry semantics."""
        if not self.is_translatable(chunk):
            raise NonTranslatableChunkError(
                f"Chunk {chunk.id} is not suitable for GPT translation."
            )

        prompt = self._prompt_builder.build_prompt(chunk, glossary)
        return self._request_translation(prompt, chunk.id)

    def is_translatable(self, chunk: Chunk) -> bool:
        """Return True when the chunk contains textual content needing translation."""
        if not chunk.text or not chunk.text.strip():
            return False
        if chunk.chunk_type in {ChunkType.IMAGE, ChunkType.METADATA}:
            return False
        return True

    def _request_translation(self, prompt: str, chunk_id: str) -> TranslationResult:
        """Invoke the GPT API once with rate limiting and parse the response payload."""
        # Estimate tokens for this request (rough approximation)
        token_estimate = self._estimate_tokens(prompt)
        
        # Create the API request function
        def make_request():
            try:
                response = self._client.chat.completions.create(
                    model=self._settings.gpt5_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=self._settings.translation_temperature,
                    response_format={"type": "json_object"},
                )
                return response
            except OpenAIRateLimitError as exc:
                # Convert OpenAI rate limit errors to our rate limit errors
                raise RateLimitError(f"OpenAI rate limit exceeded for chunk {chunk_id}: {exc}") from exc
            except OpenAIError as exc:
                raise TransientTranslationError(
                    f"GPT request for chunk {chunk_id} failed: {exc}"
                ) from exc
            except RuntimeError as exc:
                # Convert general runtime errors to transient errors for retry
                raise TransientTranslationError(
                    f"GPT request for chunk {chunk_id} failed: {exc}"
                ) from exc
        
        # Execute with rate limiting
        try:
            response = self._rate_limit_manager.execute_request(
                request_func=make_request,
                token_estimate=token_estimate,
                chunk_id=chunk_id,
                priority=Priority.NORMAL,
                timeout=120.0  # 2 minute timeout for API calls
            )
            
            # Log rate limiting stats periodically
            stats = self._rate_limit_manager.get_stats()
            if stats.requests_made % 10 == 0:  # Log every 10 requests
                self._logger.info(
                    "Rate limit stats: %d tokens used, %d requests made, queue: %d, circuit breaker: %s",
                    stats.tokens_used,
                    stats.requests_made,
                    stats.queue_size,
                    stats.circuit_breaker_state
                )
            
            return self._extract_translation_payload(response, chunk_id)
            
        except (RateLimitError, CircuitBreakerError, QueueFullError) as exc:
            # Re-raise rate limiting errors as transient errors for retry logic
            raise TransientTranslationError(f"Rate limiting error for chunk {chunk_id}: {exc}") from exc

    def _extract_translation_payload(self, response: object, chunk_id: str) -> TranslationResult:
        """Parse the GPT response object into a ``TranslationResult`` instance."""
        raw_text = None
        try:
            # Extract content from the chat completions response
            raw_text = response.choices[0].message.content
            if not raw_text:
                raise TranslationError("GPT response did not contain textual output")

            # Log raw response for debugging JSON parsing issues
            self._logger.debug("Raw API response for chunk %s: %r", chunk_id, raw_text[:200])
            
            parsed = json.loads(raw_text)
            parsed_chunk_id = parsed.get("chunk_id")
            translation_text = parsed.get("translation")
        except json.JSONDecodeError as exc:
            # Log the full raw response that caused JSON parsing to fail
            self._logger.error(
                "JSON parsing failed for chunk %s at char %d. Raw response: %r",
                chunk_id,
                getattr(exc, 'pos', -1),
                raw_text[:500] if raw_text else "No content"
            )
            
            # Try to extract partial content using fallback parsing
            partial_translation = self._attempt_fallback_json_parsing(raw_text, chunk_id)
            if partial_translation:
                self._logger.warning(
                    "Using fallback parsing for chunk %s: recovered partial translation",
                    chunk_id
                )
                return partial_translation
                
            raise TranslationError(
                f"Invalid JSON translation payload for chunk {chunk_id}: {exc}. "
                f"Raw response length: {len(raw_text) if raw_text else 0}"
            ) from exc
        except (AttributeError, IndexError) as exc:
            self._logger.error(
                "Malformed GPT response structure for chunk %s. Response type: %s, Raw: %r",
                chunk_id,
                type(response),
                raw_text[:200] if raw_text else "No content"
            )
            raise TranslationError(f"Malformed GPT response structure for chunk {chunk_id}") from exc

        if not isinstance(parsed_chunk_id, str) or not isinstance(translation_text, str):
            raise TranslationError(f"Incomplete translation payload for chunk {chunk_id}")

        if parsed_chunk_id != chunk_id:
            self._logger.warning(
                "Chunk ID mismatch: expected %s but received %s. Using expected chunk id.",
                chunk_id,
                parsed_chunk_id,
            )

        return TranslationResult(chunk_id=chunk_id, translation=translation_text)
    
    def _attempt_fallback_json_parsing(self, raw_text: str, chunk_id: str) -> Optional[TranslationResult]:
        """
        Attempt to extract translation from malformed JSON using fallback parsing strategies.
        
        This method tries multiple approaches to recover partial translations from
        truncated or malformed JSON responses from the OpenAI API.
        """
        if not raw_text or not isinstance(raw_text, str):
            return None
            
        self._logger.info("Attempting fallback JSON parsing for chunk %s", chunk_id)
        
        # Strategy 1: Try to repair truncated JSON by adding closing quotes/braces
        repaired_candidates = [
            raw_text + '"}',  # Most common case: truncated translation string
            raw_text + '","chunk_id":"' + chunk_id + '"}',  # Missing chunk_id field
            raw_text + '}',   # Missing closing brace only
            raw_text.rstrip() + '"}',  # Remove trailing whitespace first
        ]
        
        for candidate in repaired_candidates:
            try:
                parsed = json.loads(candidate)
                translation_text = parsed.get("translation", "").strip()
                if translation_text:
                    self._logger.info(
                        "Successfully repaired JSON for chunk %s using strategy: add closing",
                        chunk_id
                    )
                    return TranslationResult(chunk_id=chunk_id, translation=translation_text)
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        
        # Strategy 2: Extract translation using regex patterns
        import re
        translation_patterns = [
            r'"translation"\s*:\s*"([^"]*(?:[^"\\]|\\.)*)',  # Capture until unescaped quote or end
            r'"translation"\s*:\s*"([^"]*)',  # Capture until any quote or end
            r'translation["\s]*:["]\s*([^"]*)',  # Flexible pattern
        ]
        
        for pattern in translation_patterns:
            try:
                match = re.search(pattern, raw_text, re.DOTALL | re.IGNORECASE)
                if match and match.group(1).strip():
                    translation_text = match.group(1).strip()
                    self._logger.info(
                        "Successfully extracted translation for chunk %s using regex pattern",
                        chunk_id
                    )
                    return TranslationResult(chunk_id=chunk_id, translation=translation_text)
            except (AttributeError, IndexError):
                continue
                
        # Strategy 3: Look for any quoted text that might be the translation
        quoted_text_pattern = r'"([^"]{20,})"'  # Look for substantial quoted content
        matches = re.findall(quoted_text_pattern, raw_text)
        if matches:
            # Take the longest match as most likely to be the translation
            longest_match = max(matches, key=len)
            if len(longest_match.strip()) > 10:  # Minimum viable translation length
                self._logger.info(
                    "Using longest quoted text as fallback translation for chunk %s",
                    chunk_id
                )
                return TranslationResult(chunk_id=chunk_id, translation=longest_match.strip())
        
        self._logger.warning("All fallback parsing strategies failed for chunk %s", chunk_id)
        return None

    def _estimate_tokens(self, prompt: str) -> int:
        """Estimate the number of tokens a prompt will consume.
        
        This is a rough approximation based on character count.
        OpenAI typically uses ~4 characters per token for English text.
        We add some buffer for response tokens and JSON formatting.
        """
        # Rough token estimation: 4 chars per token + response buffer
        input_tokens = len(prompt) // 4
        response_buffer = 500  # Estimate for JSON response
        return input_tokens + response_buffer
    
    def get_rate_limit_stats(self):
        """Get current rate limiting statistics."""
        return self._rate_limit_manager.get_stats()
    
    def is_rate_limiter_healthy(self) -> bool:
        """Check if the rate limiter is in a healthy state."""
        return self._rate_limit_manager.is_healthy()
    
    def clear_rate_limit_queue(self) -> None:
        """Clear the rate limiting request queue."""
        self._rate_limit_manager.clear_queue()
        self._logger.info("Cleared rate limit queue")


class ChunkTranslationService:
    """High-level service orchestrating chunk extraction and translation."""

    def __init__(self, chunker: DocxChunker, translator: GptTranslator) -> None:
        self._chunker = chunker
        self._translator = translator
        self._logger = get_logger(self.__class__.__name__)

    def translate_document(
        self,
        document: DocxDocument,
        glossary: Optional[Mapping[str, str]] = None,
        *,
        translation_cache: Optional["TranslationCache"] = None,
        input_file_path: Optional[str] = None,
        input_file_hash: Optional[str] = None,
        progress_callback: Optional[callable] = None,
    ) -> Dict[str, str]:
        """Extract chunks, translate them, and return a mapping of chunk_id → translation."""
        chunks = self._chunker.extract_chunks(document)
        
        print(f"\n📋 Document Analysis Complete")
        print(f"   📊 Extracted {len(chunks):,} chunks for processing")
        
        translatable_count = sum(1 for chunk in chunks if self._translator.is_translatable(chunk))
        print(f"   🔤 Translatable chunks: {translatable_count:,}")
        print(f"   ⏭️  Skipped chunks: {len(chunks) - translatable_count:,}")

        # Try to pass cache parameters if the translator supports them
        try:
            translations = self._translator.translate_chunks(
                chunks,
                glossary,
                translation_cache=translation_cache,
                input_file_path=input_file_path,
                input_file_hash=input_file_hash,
                progress_callback=progress_callback
            )
        except TypeError:
            # Fallback to old method signature for backward compatibility
            translations = self._translator.translate_chunks(chunks, glossary)

        # Validate translation results
        missing_translations = []
        for chunk in chunks:
            if chunk.id in translations:
                continue
            if self._translator.is_translatable(chunk):
                missing_translations.append(chunk.id)
        
        if missing_translations:
            print(f"\n⚠️  Warning: {len(missing_translations)} translatable chunks missing translations")
            for chunk_id in missing_translations[:5]:  # Show first 5
                print(f"      • {chunk_id}")
            if len(missing_translations) > 5:
                print(f"      • ... and {len(missing_translations) - 5} more")

        return {chunk.id: translations[chunk.id] for chunk in chunks if chunk.id in translations}

    def extract_chunks(self, document: DocxDocument) -> Sequence[Chunk]:
        """Expose chunk extraction for orchestrator coordination."""
        return self._chunker.extract_chunks(document)

    def translate_chunk_with_retry(
        self,
        chunk: Chunk,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> Tuple[Optional[TranslationResult], int]:
        """Translate a single chunk via the underlying translator with retry semantics."""
        return self._translator.translate_chunk_with_retry(chunk, glossary)

    def is_chunk_translatable(self, chunk: Chunk) -> bool:
        """Expose translator translatability checks."""
        return self._translator.is_translatable(chunk)