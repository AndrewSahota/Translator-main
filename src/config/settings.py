"""Application configuration for translation settings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from pydantic import Field
from pydantic_settings import BaseSettings

if TYPE_CHECKING:  # pragma: no cover - imports for type checking only
    from src.pipeline.orchestrator import TranslationPipeline


class TranslationSettings(BaseSettings):
    """Runtime configuration values required for invoking the translation service.

    Values are read from environment variables when available, otherwise sensible defaults
    are applied to enable local development without extensive setup.
    """

    openai_api_key: Optional[str] = Field(default=None, env="OPENAI_API_KEY")
    gpt5_model: str = Field(default="gpt-4.1", env="GPT5_MODEL")
    translation_temperature: float = Field(default=0.2, env="TRANSLATION_TEMPERATURE")
    max_retries: int = Field(default=3, env="TRANSLATION_MAX_RETRIES")
    retry_backoff_seconds: float = Field(
        default=1.5,
        env="TRANSLATION_RETRY_BACKOFF_SECONDS",
    )
    
    # Memory streaming configuration
    enable_streaming: bool = Field(default=True, env="ENABLE_STREAMING")
    chunk_size_mb: int = Field(default=5, env="CHUNK_SIZE_MB")
    max_memory_mb: int = Field(default=3000, env="MAX_MEMORY_MB")
    prefetch_segments: int = Field(default=2, env="PREFETCH_SEGMENTS")
    auto_cleanup: bool = Field(default=True, env="AUTO_CLEANUP")
    stream_threshold_mb: float = Field(default=1.0, env="STREAM_THRESHOLD_MB")
    
    # Rate limiting configuration
    tokens_per_minute: int = Field(default=40000, env="TOKENS_PER_MINUTE")
    requests_per_minute: int = Field(default=500, env="REQUESTS_PER_MINUTE")
    max_queue_size: int = Field(default=1000, env="MAX_QUEUE_SIZE")
    circuit_breaker_enabled: bool = Field(default=True, env="CIRCUIT_BREAKER_ENABLED")
    circuit_breaker_failure_threshold: int = Field(default=10, env="CIRCUIT_BREAKER_FAILURE_THRESHOLD")
    circuit_breaker_timeout_seconds: int = Field(default=60, env="CIRCUIT_BREAKER_TIMEOUT_SECONDS")
    
    # Safe document formatting preservation configuration
    preserve_fonts: bool = Field(default=True, env="PRESERVE_FONTS")
    preserve_hyperlinks: bool = Field(default=True, env="PRESERVE_HYPERLINKS")
    preserve_embedded_objects: bool = Field(default=True, env="PRESERVE_EMBEDDED_OBJECTS")
    distribute_formatting_proportionally: bool = Field(default=True, env="DISTRIBUTE_FORMATTING_PROPORTIONALLY")
    validate_after_change: bool = Field(default=True, env="VALIDATE_AFTER_CHANGE")
    use_safe_formatting: bool = Field(default=True, env="USE_SAFE_FORMATTING")
    formatting_fallback_enabled: bool = Field(default=True, env="FORMATTING_FALLBACK_ENABLED")
    max_formatting_attempts: int = Field(default=3, env="MAX_FORMATTING_ATTEMPTS")
    
    # Robust DOCX parsing configuration
    tolerance_level: str = Field(default="lenient", env="TOLERANCE_LEVEL")  # strict, lenient, permissive
    enable_recovery: bool = Field(default=True, env="ENABLE_RECOVERY")
    progressive_enhancement: bool = Field(default=True, env="PROGRESSIVE_ENHANCEMENT")
    fallback_on_error: bool = Field(default=True, env="FALLBACK_ON_ERROR")
    parsing_strategy: str = Field(default="auto", env="PARSING_STRATEGY")  # modern, legacy, auto
    max_parsing_attempts: int = Field(default=3, env="MAX_PARSING_ATTEMPTS")
    enable_robust_parsing: bool = Field(default=True, env="ENABLE_ROBUST_PARSING")
    log_parsing_failures: bool = Field(default=True, env="LOG_PARSING_FAILURES")
    validate_document_integrity: bool = Field(default=True, env="VALIDATE_DOCUMENT_INTEGRITY")
    
    # Parallel translation configuration
    max_parallel_chunks: int = Field(default=8, env="MAX_PARALLEL_CHUNKS", description="Number of chunks to translate concurrently")

    # Checkpoint system configuration
    enable_checkpoints: bool = Field(default=True, env="ENABLE_CHECKPOINTS", description="Enable checkpoint/resume functionality")
    checkpoint_interval: int = Field(default=25, env="CHECKPOINT_INTERVAL", description="Number of chunks between checkpoints")
    checkpoint_max_files: int = Field(default=10, env="CHECKPOINT_MAX_FILES", description="Maximum number of checkpoint files to retain")
    checkpoint_directory: str = Field(default=".checkpoints", env="CHECKPOINT_DIRECTORY", description="Directory name for checkpoint files")
    
    # File path configuration
    input_file: Optional[str] = Field(default=None, env="INPUT_FILE")
    output_file: Optional[str] = Field(default=None, env="OUTPUT_FILE")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


def build_translation_pipeline(settings: Optional["TranslationSettings"] = None) -> "TranslationPipeline":
    """Construct a TranslationPipeline instance with default chunker and rate-limited GPT translator."""
    from src.chunking.docx_chunker import DocxChunker
    from src.pipeline.orchestrator import TranslationPipeline
    from src.translation.translator import ChunkTranslationService, GptTranslator
    from src.translation.rate_limiter import RateLimitManager

    resolved_settings = settings or TranslationSettings()
    chunker = DocxChunker()
    
    # Create rate limit manager and translator with rate limiting
    rate_limit_manager = RateLimitManager(resolved_settings)
    translator = GptTranslator(
        settings=resolved_settings,
        rate_limit_manager=rate_limit_manager
    )
    translation_service = ChunkTranslationService(chunker, translator)

    return TranslationPipeline(
        settings=resolved_settings,
        chunker=chunker,
        translator=translator,
        translation_service=translation_service,
    )