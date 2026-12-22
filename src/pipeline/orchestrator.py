"""Translation pipeline orchestration."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional, TYPE_CHECKING

from src.chunking.docx_chunker import DocxChunker
from src.io.docx_loader import DocxLoader
from src.io.docx_writer import DocxPersistence, DocxRewriter
from src.io.robust_docx_loader import RobustDocxLoader
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.pipeline.checkpoint_manager import CheckpointManager
from src.pipeline.checkpoint_detector import CheckpointDetector
from src.translation.translator import ChunkTranslationService, GptTranslator
from src.utils.logging import get_logger

if TYPE_CHECKING:
    from src.config.settings import TranslationSettings
    from src.translation.translation_cache import TranslationCache


class TranslationPipeline:
    """Coordinates the end-to-end DOCX translation workflow."""

    def __init__(
        self,
        *,
        settings: Optional["TranslationSettings"] = None,
        loader: Optional[DocxLoader] = None,
        chunker: Optional[DocxChunker] = None,
        translator: Optional[GptTranslator] = None,
        translation_service: Optional[ChunkTranslationService] = None,
        rewriter: Optional[DocxRewriter] = None,
        persistence: Optional[DocxPersistence] = None,
    ) -> None:
        # Store settings for intelligent loader selection
        self._settings = settings
        
        self._loader = loader or DocxLoader()
        self._robust_loader = RobustDocxLoader() if settings else None
        self._streaming_loader = StreamingDocxLoader(settings) if settings else None
        self._rewriter = rewriter or DocxRewriter()
        self._persistence = persistence or DocxPersistence()
        
        # Initialize checkpoint manager if settings are available
        self._checkpoint_manager = CheckpointManager(settings) if settings else None
        
        # Initialize checkpoint detector if checkpoint manager is available
        self._checkpoint_detector = CheckpointDetector(self._checkpoint_manager, settings) if self._checkpoint_manager else None

        if translation_service is None:
            resolved_chunker = chunker or DocxChunker()
            resolved_translator = translator or GptTranslator()
            translation_service = ChunkTranslationService(resolved_chunker, resolved_translator)
        else:
            # Improved chunker resolution logic with null checks
            resolved_chunker = chunker
            if resolved_chunker is None:
                # Try to get chunker from translation_service
                service_chunker = getattr(translation_service, "_chunker", None)
                if service_chunker is not None:
                    resolved_chunker = service_chunker
                else:
                    # Fall back to default chunker
                    resolved_chunker = DocxChunker()
                    # Initialize logger early if needed for warning
                    if not hasattr(self, '_logger'):
                        self._logger = get_logger(self.__class__.__name__)
                    self._logger.warning("Translation service has no chunker, using default DocxChunker")

        self._chunker = resolved_chunker
        self._translation_service = translation_service
        self._logger = get_logger(self.__class__.__name__)

    def run(
        self,
        input_path: Path,
        output_path: Optional[Path] = None,
        glossary: Optional[Mapping[str, str]] = None,
        checkpoint_config: Optional[dict] = None,
    ) -> Path:
        """Execute the translation pipeline for the given document path.

        Args:
            input_path: Path to the source DOCX file.
            output_path: Optional target path for the translated document.
            glossary: Optional mapping of phrases to preferred translations.
            checkpoint_config: Optional checkpoint configuration from CLI.

        Returns:
            The resolved output path where the translated document was persisted.

        Raises:
            FileNotFoundError: If the input file does not exist.
            RuntimeError: If critical pipeline operations fail.
        """
        try:
            resolved_input = Path(input_path)
            if not resolved_input.exists():
                raise FileNotFoundError(f"Input document not found: {resolved_input}")

            # Calculate input file hash for resume detection and checkpoint integrity
            input_file_hash = ""
            if self._checkpoint_manager:
                try:
                    input_file_hash = self._checkpoint_manager.calculate_file_hash(resolved_input)
                    self._logger.debug(f"Input file hash: {input_file_hash[:16]}...")
                except Exception as e:
                    self._logger.warning("Failed to calculate input file hash: %s", e)

            # Check for resume opportunity using checkpoint detector
            should_resume = False
            resume_checkpoint = None
            
            if self._checkpoint_detector and self._settings and self._settings.enable_checkpoints:
                try:
                    should_resume, resume_checkpoint = self._checkpoint_detector.should_resume(
                        str(resolved_input), input_file_hash, checkpoint_config
                    )
                    
                    if should_resume and resume_checkpoint:
                        self._display_checkpoint_resume_info(resume_checkpoint)
                    elif not should_resume:
                        print("✨ Starting fresh translation")
                        
                except Exception as e:
                    self._logger.warning("Error during resume detection: %s", e)
                    should_resume = False
                    resume_checkpoint = None

            self._logger.info("Loading document from %s", resolved_input)
            
            # Intelligent loader selection based on file size
            should_use_streaming = False
            if self._settings and self._streaming_loader:
                try:
                    file_size_mb = resolved_input.stat().st_size / (1024 * 1024)
                    should_use_streaming = (
                        self._settings.enable_streaming and
                        file_size_mb >= self._settings.stream_threshold_mb
                    )
                    self._logger.info(
                        "File size: %.2f MB, streaming threshold: %.2f MB, using streaming: %s",
                        file_size_mb, self._settings.stream_threshold_mb, should_use_streaming
                    )
                except Exception as e:
                    self._logger.warning("Failed to check file size for streaming decision: %s", e)
            
            try:
                if should_use_streaming:
                    self._logger.info("Using robust loader for large document (streaming loader has XML issues)")
                    # Temporarily use RobustDocxLoader instead of broken StreamingDocxLoader
                    document_or_result = self._robust_loader.load_document_safe(resolved_input)
                else:
                    self._logger.info("Using regular loader for standard document")
                    document_or_result = self._loader.load_document(resolved_input)
                    
                if document_or_result is None:
                    raise RuntimeError("Document loader returned None")
            except Exception as e:
                self._logger.error("Failed to load document: %s", e)
                raise RuntimeError(f"Failed to load document from {resolved_input}: {e}") from e

            self._logger.info("Extracting chunks via DocxChunker")
            try:
                chunks = self._chunker.extract_chunks(document_or_result)
                if chunks is None:
                    chunks = []
                    self._logger.warning("Chunker returned None, using empty chunk list")
                self._logger.info("Extracted %d chunks", len(chunks))
            except Exception as e:
                self._logger.error("Failed to extract chunks: %s", e)
                raise RuntimeError(f"Failed to extract chunks: {e}") from e

            # Create and initialize translation cache
            translation_cache: Optional["TranslationCache"] = None
            
            if self._checkpoint_manager and self._settings and self._settings.enable_checkpoints:
                try:
                    from src.translation.translation_cache import TranslationCache
                    
                    # Create translation cache
                    translation_cache = TranslationCache(self._checkpoint_manager, self._settings)
                    self._logger.info("Created translation cache with checkpoint support")
                    
                    # Load from checkpoint if resuming
                    if should_resume and resume_checkpoint:
                        translation_cache.restore_from_checkpoint(resume_checkpoint)
                        
                        # Get resume statistics
                        resume_stats = translation_cache.get_resume_statistics()
                        print(f"\n✅ Cache Restored Successfully")
                        print(f"   📊 Loaded {resume_stats['cached_translations']:,} cached translations")
                        print(f"   🎯 Progress: {resume_stats['completed_chunks']:,}/{resume_stats['total_chunks']:,} chunks ({resume_stats['progress_percentage']:.1f}%)")
                        print(f"   🔄 Remaining: {resume_stats['remaining_chunks']:,} chunks to translate")
                        
                        # Display progress bar for resumed state
                        self._display_translation_progress(
                            resume_stats["completed_chunks"],
                            resume_stats["total_chunks"],
                            is_resume=True
                        )
                        print()  # Extra line for spacing
                    else:
                        self._logger.info("Starting fresh translation (no cache restoration)")
                    
                except Exception as e:
                    self._logger.warning("Failed to initialize translation cache: %s. Continuing without cache.", e)
                    translation_cache = None
                    should_resume = False
                    resume_checkpoint = None

            self._logger.info("Translating document via ChunkTranslationService")
            try:
                # Extract document for translation service
                actual_document = document_or_result.document if hasattr(document_or_result, 'document') else document_or_result
                
                # Create progress callback
                def progress_callback(current: int, total: int, is_resume: bool = False):
                    self._display_translation_progress(current, total, is_resume)
                
                translations = self._translation_service.translate_document(
                    actual_document,
                    glossary,
                    translation_cache=translation_cache,
                    input_file_path=str(resolved_input),
                    input_file_hash=input_file_hash,
                    progress_callback=progress_callback
                )
                if translations is None:
                    translations = {}
                    print("\n⚠️  Warning: Translation service returned None, using empty translations")
                
                translation_count = len(translations)
                print(f"\n📋 Translation Results: {translation_count:,} chunks translated")
                
                # Create final checkpoint if cache was used
                if translation_cache and translation_count > 0:
                    final_checkpoint_id = translation_cache.create_checkpoint(
                        str(resolved_input),
                        input_file_hash,
                        glossary_path=None  # TODO: Add glossary path if glossary comes from file
                    )
                    if final_checkpoint_id:
                        progress_info = translation_cache.get_progress_info()
                        print(f"\n💾 Final checkpoint created: {final_checkpoint_id[:8]}...")
                        print(f"   ✅ Translation complete: {progress_info['completed_chunks']:,}/{progress_info['total_chunks']:,} chunks (100%)")
                        print(f"   📈 Cache efficiency: {progress_info['cache_size']:,} translations cached")
                    else:
                        print("⚠️  Warning: Failed to create final checkpoint")
                    
            except Exception as e:
                self._logger.error("Failed to translate document: %s", e)
                raise RuntimeError(f"Failed to translate document: {e}") from e

            self._logger.info("Applying %d translations to document", len(translations))
            try:
                self._rewriter.apply_translations(actual_document, translations)
            except Exception as e:
                self._logger.error("Failed to apply translations: %s", e)
                raise RuntimeError(f"Failed to apply translations: {e}") from e

            resolved_output = self._resolve_output_path(resolved_input, output_path)
            self._logger.info("Saving translated document to %s", resolved_output)
            try:
                self._persistence.save_document(actual_document, resolved_output)
            except Exception as e:
                self._logger.error("Failed to save document: %s", e)
                raise RuntimeError(f"Failed to save document to {resolved_output}: {e}") from e

            return resolved_output

        except (FileNotFoundError, RuntimeError):
            # Re-raise these specific exceptions
            raise
        except Exception as e:
            self._logger.error("Unexpected error in translation pipeline: %s", e)
            raise RuntimeError(f"Unexpected error in translation pipeline: {e}") from e

    def _display_checkpoint_resume_info(self, checkpoint_data) -> None:
        """Display comprehensive resume information."""
        print(f"\n🔄 Resuming Translation")
        print("=" * 50)
        print(f"📁 Checkpoint: {checkpoint_data.checkpoint_id[:8]}...")
        print(f"📊 Progress: {checkpoint_data.completed_chunks:,}/{checkpoint_data.total_chunks:,} chunks ({checkpoint_data.get_progress_percentage():.1f}%)")
        print(f"📅 Created: {checkpoint_data.timestamp.strftime('%Y-%m-%d %H:%M:%S')}")
        
        # Calculate time and cost savings
        if checkpoint_data.completed_chunks > 0:
            time_seconds = checkpoint_data.completed_chunks * 3  # ~3 seconds per chunk
            if time_seconds >= 3600:
                time_display = f"{time_seconds // 3600}h {(time_seconds % 3600) // 60}m"
            elif time_seconds >= 60:
                time_display = f"{time_seconds // 60}m {time_seconds % 60}s"
            else:
                time_display = f"{time_seconds}s"
            
            cost_saved = checkpoint_data.completed_chunks * 0.003  # ~$0.003 per chunk estimate
            print(f"⏱️  Time Saved: ~{time_display}")
            print(f"💰 Cost Saved: ~${cost_saved:.2f}")
        
        remaining = checkpoint_data.get_remaining_chunks()
        print(f"🔄 Remaining: {remaining:,} chunks to translate")
        print()

    def _display_translation_progress(self, current: int, total: int, is_resume: bool = False) -> None:
        """Enhanced progress display with time estimates and resume status."""
        if total == 0:
            return
        
        percentage = (current / total) * 100
        progress_bar_width = 30
        filled_width = int(progress_bar_width * percentage / 100)
        bar = "█" * filled_width + "░" * (progress_bar_width - filled_width)
        
        status_icon = "🔄" if is_resume else "⚡"
        status_text = "Resuming" if is_resume else "Translating"
        
        # Estimate remaining time
        if current > 0 and not is_resume:
            avg_time_per_chunk = 3  # seconds
            remaining_chunks = total - current
            remaining_seconds = remaining_chunks * avg_time_per_chunk
            
            if remaining_seconds < 60:
                eta_display = f"ETA: {remaining_seconds}s"
            elif remaining_seconds < 3600:
                eta_display = f"ETA: {remaining_seconds // 60}m"
            else:
                hours = remaining_seconds // 3600
                minutes = (remaining_seconds % 3600) // 60
                eta_display = f"ETA: {hours}h {minutes}m"
        else:
            eta_display = ""
        
        print(f"\r{status_icon} {status_text}: [{bar}] {percentage:.1f}% ({current:,}/{total:,}) {eta_display}", end="", flush=True)
        
        if current == total:
            print()  # New line when complete

    def _display_checkpoint_creation(self, checkpoint_id: str, progress: float) -> None:
        """Show checkpoint creation notifications."""
        print(f"💾 Checkpoint saved: {checkpoint_id[:8]}... ({progress:.1f}% complete)")

    def _resolve_output_path(self, input_path: Path, output_path: Optional[Path]) -> Path:
        if output_path is not None:
            return Path(output_path)

        stem = input_path.stem
        suffix = input_path.suffix or ".docx"
        candidate_name = f"{stem}_translated{suffix}"
        return input_path.with_name(candidate_name)