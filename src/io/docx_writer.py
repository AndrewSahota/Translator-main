"""Utilities for persisting DOCX documents and applying translations."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from src.io.safe_docx_writer import SafeDocxRewriter

from docx.document import Document as DocxDocument
from docx.text.paragraph import Paragraph

from src.chunking.docx_chunker import DocxChunker
from src.config.settings import TranslationSettings
from src.models.chunk import Chunk
from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class DocxPersistence:
    """Handles saving python-docx Document objects to disk."""

    @staticmethod
    def save_document(document: DocxDocument, output_path: Path) -> None:
        """Persist the provided Document to the filesystem."""
        if document is None:
            raise ValueError("Cannot save None document")
            
        if output_path is None:
            raise ValueError("Output path cannot be None")
            
        try:
            # Ensure parent directories exist
            output_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Validate that we can write to the target location
            if output_path.exists() and not output_path.is_file():
                raise ValueError(f"Output path exists but is not a file: {output_path}")
                
            # Save the document
            document.save(str(output_path))
            LOGGER.info("Successfully saved document to %s", output_path)
            
        except PermissionError as e:
            LOGGER.error("Permission denied writing to %s: %s", output_path, e)
            raise RuntimeError(f"Permission denied writing to {output_path}: {e}") from e
        except OSError as e:
            LOGGER.error("OS error saving document to %s: %s", output_path, e)
            raise RuntimeError(f"Failed to save document to {output_path}: {e}") from e
        except Exception as e:
            LOGGER.error("Unexpected error saving document: %s", e)
            raise RuntimeError(f"Unexpected error saving document to {output_path}: {e}") from e


class DocxRewriter:
    """Applies translated text back into a DOCX document with optional safe formatting preservation."""

    def __init__(self, settings: Optional[TranslationSettings] = None):
        """Initialize DocxRewriter with optional settings for safe formatting preservation."""
        self.settings = settings or TranslationSettings()
        self._safe_rewriter: Optional["SafeDocxRewriter"] = None
        
    @property
    def safe_rewriter(self) -> "SafeDocxRewriter":
        """Lazy-initialize safe rewriter when needed."""
        if self._safe_rewriter is None:
            from src.io.safe_docx_writer import SafeDocxRewriter
            self._safe_rewriter = SafeDocxRewriter(self.settings)
        return self._safe_rewriter

    def apply_translations(self, document: DocxDocument, translations: Mapping[str, str]) -> None:
        """Rewrite the provided document with translated strings, where available."""
        self._apply_translations_impl(document, translations, use_safe_formatting=self.settings.use_safe_formatting)

    @staticmethod
    def apply_translations_static(document: DocxDocument, translations: Mapping[str, str]) -> None:
        """Static version of apply_translations for backward compatibility."""
        rewriter = DocxRewriter()
        rewriter.apply_translations(document, translations)

    def _apply_translations_impl(
        self,
        document: DocxDocument,
        translations: Mapping[str, str],
        use_safe_formatting: bool = True
    ) -> None:
        """Internal implementation of apply_translations with formatting options."""
        if document is None:
            raise ValueError("Cannot apply translations to None document")
            
        if translations is None:
            LOGGER.debug("No translations provided (None); skipping rewrite.")
            return
            
        if not translations:
            LOGGER.debug("No translations provided (empty); skipping rewrite.")
            return

        try:
            chunker = DocxChunker()
            applied_count = 0
            error_count = 0
            safe_formatting_count = 0
            
            # Initialize safe rewriter if needed
            safe_rewriter = self.safe_rewriter if use_safe_formatting else None
            
            for chunk, paragraph in chunker.iter_chunk_targets(document):
                if chunk is None or paragraph is None:
                    LOGGER.warning("Skipping None chunk or paragraph")
                    error_count += 1
                    continue
                    
                if not hasattr(chunk, 'id') or chunk.id is None:
                    LOGGER.warning("Chunk has no valid ID, skipping")
                    error_count += 1
                    continue
                    
                translated = translations.get(chunk.id)
                if chunk.id not in translations:
                    continue
                    
                # Handle None translated text by converting to empty string
                if translated is None:
                    translated = ""
                    
                try:
                    if use_safe_formatting and safe_rewriter:
                        # Try safe formatting preservation first
                        success = safe_rewriter.apply_chunk_translation_safe(chunk, paragraph, translated)
                        if success:
                            applied_count += 1
                            safe_formatting_count += 1
                        else:
                            # Safe formatting failed, error already logged by safe rewriter
                            error_count += 1
                    else:
                        # Use legacy approach
                        DocxRewriter._apply_chunk_translation_legacy(chunk, paragraph, translated)
                        applied_count += 1
                        
                except Exception as e:
                    LOGGER.error("Failed to apply translation for chunk %s: %s", chunk.id, e)
                    error_count += 1
                    
            if use_safe_formatting and safe_rewriter:
                stats = safe_rewriter.get_formatting_stats()
                LOGGER.info(
                    "Applied %d translations successfully (%d with safe formatting, %.1f%% success rate), %d errors",
                    applied_count, safe_formatting_count, stats.get('success_rate', 0.0), error_count
                )
            else:
                LOGGER.info("Applied %d translations successfully (legacy mode), %d errors", applied_count, error_count)
            
        except Exception as e:
            LOGGER.error("Critical error applying translations: %s", e)
            raise RuntimeError(f"Failed to apply translations: {e}") from e

    @staticmethod
    def _apply_chunk_translation_legacy(chunk: Chunk, paragraph: Paragraph, translated_text: str) -> None:
        """Replace the text within the provided paragraph using legacy approach (destroys formatting)."""
        if chunk is None or paragraph is None:
            raise ValueError("Chunk and paragraph cannot be None")
            
        if translated_text is None:
            LOGGER.warning("Translated text is None for chunk %s, using empty string",
                         getattr(chunk, 'id', 'unknown'))
            translated_text = ""
            
        try:
            LOGGER.debug("Applying legacy translation to chunk %s", getattr(chunk, 'id', 'unknown'))
            paragraph.text = translated_text
        except Exception as e:
            chunk_id = getattr(chunk, 'id', 'unknown')
            LOGGER.error("Error setting paragraph text for chunk %s: %s", chunk_id, e)
            raise RuntimeError(f"Failed to set paragraph text for chunk {chunk_id}: {e}") from e

    # Maintain backward compatibility with static method
    @staticmethod
    def _apply_chunk_translation(chunk: Chunk, paragraph: Paragraph, translated_text: str) -> None:
        """Backward compatibility method - uses legacy approach."""
        DocxRewriter._apply_chunk_translation_legacy(chunk, paragraph, translated_text)

    def get_formatting_stats(self) -> dict:
        """Get formatting preservation statistics if safe rewriter was used."""
        if self._safe_rewriter:
            return self._safe_rewriter.get_formatting_stats()
        return {'message': 'Safe formatting not enabled or used'}

    def reset_formatting_stats(self) -> None:
        """Reset formatting preservation statistics."""
        if self._safe_rewriter:
            self._safe_rewriter.reset_stats()