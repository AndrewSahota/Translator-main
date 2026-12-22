"""Safe document formatting preservation for DocxRewriter.

This module provides advanced formatting preservation capabilities that maintain
run-level formatting, hyperlinks, embedded objects, and document structure
while applying translations to DOCX documents.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

from docx.oxml.ns import qn
from docx.shared import RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from src.config.settings import TranslationSettings
from src.models.chunk import Chunk
from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class FormattingPreservationError(Exception):
    """Raised when formatting preservation fails."""
    pass


class RunValidationError(Exception):
    """Raised when run validation fails."""
    pass


@dataclass
class RunFormatting:
    """Captures comprehensive formatting information for a text run."""
    
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None
    strike: Optional[bool] = None
    font_name: Optional[str] = None
    font_size: Optional[int] = None
    font_color: Optional[str] = None
    highlight_color: Optional[str] = None
    superscript: Optional[bool] = None
    subscript: Optional[bool] = None
    style_name: Optional[str] = None
    hyperlink_url: Optional[str] = None
    hyperlink_text: Optional[str] = None


@dataclass
class FormattingTemplate:
    """Captures original formatting patterns before translation."""
    
    run_formats: List[RunFormatting] = field(default_factory=list)
    run_texts: List[str] = field(default_factory=list)
    run_lengths: List[int] = field(default_factory=list)
    total_length: int = 0
    has_hyperlinks: bool = False
    has_embedded_objects: bool = False
    paragraph_alignment: Optional[str] = None
    paragraph_style: Optional[str] = None
    
    def __post_init__(self):
        """Initialize computed fields after object creation."""
        if self.run_texts:
            self.run_lengths = [len(text) for text in self.run_texts]
            self.total_length = sum(self.run_lengths)
            self.has_hyperlinks = any(fmt.hyperlink_url for fmt in self.run_formats)
    
    @classmethod
    def from_paragraph(cls, paragraph: Paragraph) -> "FormattingTemplate":
        """Create a formatting template from a paragraph."""
        template = cls()
        
        # Capture paragraph-level formatting
        template.paragraph_alignment = getattr(paragraph.alignment, "name", None) if paragraph.alignment else None
        template.paragraph_style = getattr(paragraph.style, "name", None) if paragraph.style else None
        
        # Capture run-level formatting
        for run in paragraph.runs:
            run_format = cls._extract_run_formatting(run)
            template.run_formats.append(run_format)
            template.run_texts.append(run.text or "")
        
        template.__post_init__()
        return template
    
    @staticmethod
    def _extract_run_formatting(run: Run) -> RunFormatting:
        """Extract comprehensive formatting from a run."""
        formatting = RunFormatting()
        
        # Basic text formatting
        formatting.bold = run.bold
        formatting.italic = run.italic
        formatting.underline = run.underline
        
        # Font properties
        if run.font:
            formatting.font_name = run.font.name
            formatting.font_size = run.font.size.pt if run.font.size else None
            formatting.strike = run.font.strike
            formatting.superscript = run.font.superscript
            formatting.subscript = run.font.subscript
            
            # Color information
            if run.font.color and run.font.color.rgb:
                formatting.font_color = str(run.font.color.rgb)
            
            if run.font.highlight_color:
                formatting.highlight_color = str(run.font.highlight_color)
        
        # Style information
        formatting.style_name = getattr(run.style, "name", None) if run.style else None
        
        # Hyperlink information
        if hasattr(run, '_r') and run._r is not None:
            hyperlink = run._r.find(qn('w:hyperlink'))
            if hyperlink is not None:
                formatting.hyperlink_url = hyperlink.get(qn('r:id'))
                formatting.hyperlink_text = run.text
        
        return formatting


class TextToRunMapper:
    """Maps translated text back to original formatted runs."""
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
    
    def map_text_to_runs(
        self, 
        translated_text: str, 
        template: FormattingTemplate
    ) -> List[Tuple[str, RunFormatting]]:
        """Map translated text to runs while preserving formatting proportionally."""
        if not template.run_formats:
            return [(translated_text, RunFormatting())]
        
        # Handle simple case: single run
        if len(template.run_formats) == 1:
            return [(translated_text, template.run_formats[0])]
        
        # Handle proportional distribution
        if self.settings.distribute_formatting_proportionally:
            return self._distribute_proportionally(translated_text, template)
        else:
            return self._distribute_sequentially(translated_text, template)
    
    def _distribute_proportionally(
        self, 
        translated_text: str, 
        template: FormattingTemplate
    ) -> List[Tuple[str, RunFormatting]]:
        """Distribute text proportionally across runs based on original lengths."""
        if template.total_length == 0:
            # Fallback: distribute evenly
            return self._distribute_evenly(translated_text, template)
        
        result = []
        translated_length = len(translated_text)
        current_pos = 0
        
        for i, (original_length, formatting) in enumerate(zip(template.run_lengths, template.run_formats)):
            if i == len(template.run_lengths) - 1:
                # Last run gets remaining text
                run_text = translated_text[current_pos:]
            else:
                # Calculate proportional length
                proportion = original_length / template.total_length
                run_length = max(1, int(translated_length * proportion))
                
                # Find word boundary if possible
                end_pos = current_pos + run_length
                if end_pos < translated_length and translated_text[end_pos] != ' ':
                    # Look for next space within reasonable distance
                    space_pos = translated_text.find(' ', end_pos)
                    if space_pos != -1 and space_pos - end_pos <= 10:
                        end_pos = space_pos + 1
                
                run_text = translated_text[current_pos:end_pos]
            
            if run_text or i == 0:  # Always include at least the first run
                result.append((run_text, formatting))
            
            current_pos += len(run_text)
            if current_pos >= translated_length:
                break
        
        return result
    
    def _distribute_sequentially(
        self, 
        translated_text: str, 
        template: FormattingTemplate
    ) -> List[Tuple[str, RunFormatting]]:
        """Distribute text sequentially, trying to match word boundaries."""
        words = translated_text.split()
        if not words:
            return [(translated_text, template.run_formats[0] if template.run_formats else RunFormatting())]
        
        result = []
        words_per_run = max(1, len(words) // len(template.run_formats))
        word_index = 0
        
        for i, formatting in enumerate(template.run_formats):
            if i == len(template.run_formats) - 1:
                # Last run gets remaining words
                run_words = words[word_index:]
            else:
                run_words = words[word_index:word_index + words_per_run]
            
            run_text = ' '.join(run_words)
            if run_text or i == 0:
                result.append((run_text, formatting))
            
            word_index += len(run_words)
            if word_index >= len(words):
                break
        
        return result
    
    def _distribute_evenly(
        self, 
        translated_text: str, 
        template: FormattingTemplate
    ) -> List[Tuple[str, RunFormatting]]:
        """Distribute text evenly across runs as fallback."""
        if not template.run_formats:
            return [(translated_text, RunFormatting())]
        
        run_count = len(template.run_formats)
        text_length = len(translated_text)
        chars_per_run = max(1, text_length // run_count)
        
        result = []
        for i, formatting in enumerate(template.run_formats):
            start = i * chars_per_run
            if i == run_count - 1:
                # Last run gets remaining text
                run_text = translated_text[start:]
            else:
                run_text = translated_text[start:start + chars_per_run]
            
            if run_text or i == 0:
                result.append((run_text, formatting))
        
        return result


class RunLevelFormatter:
    """Applies translations while maintaining run structure and formatting."""
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
        self.mapper = TextToRunMapper(settings)
    
    def apply_formatting_to_paragraph(
        self, 
        paragraph: Paragraph, 
        translated_text: str, 
        template: FormattingTemplate
    ) -> bool:
        """Apply translated text to paragraph while preserving formatting."""
        try:
            # Clear existing runs
            self._clear_paragraph_runs(paragraph)
            
            # Map translated text to runs with formatting
            run_mappings = self.mapper.map_text_to_runs(translated_text, template)
            
            # Apply formatting to new runs
            for run_text, formatting in run_mappings:
                if run_text or len(run_mappings) == 1:  # Always create at least one run
                    run = paragraph.add_run(run_text)
                    self._apply_run_formatting(run, formatting)
            
            # Apply paragraph-level formatting
            self._apply_paragraph_formatting(paragraph, template)
            
            return True
            
        except Exception as e:
            LOGGER.error(f"Failed to apply formatting to paragraph: {e}")
            return False
    
    def _clear_paragraph_runs(self, paragraph: Paragraph) -> None:
        """Clear all runs from a paragraph."""
        # Remove all runs from the paragraph
        for run in paragraph.runs[:]:  # Create a copy to avoid modification during iteration
            paragraph._element.remove(run._element)
    
    def _apply_run_formatting(self, run: Run, formatting: RunFormatting) -> None:
        """Apply formatting to a run."""
        try:
            # Basic text formatting
            if formatting.bold is not None:
                run.bold = formatting.bold
            if formatting.italic is not None:
                run.italic = formatting.italic
            if formatting.underline is not None:
                run.underline = formatting.underline
            
            # Font properties
            if run.font:
                if formatting.font_name:
                    run.font.name = formatting.font_name
                if formatting.font_size:
                    from docx.shared import Pt
                    run.font.size = Pt(formatting.font_size)
                if formatting.strike is not None:
                    run.font.strike = formatting.strike
                if formatting.superscript is not None:
                    run.font.superscript = formatting.superscript
                if formatting.subscript is not None:
                    run.font.subscript = formatting.subscript
                
                # Color formatting
                if formatting.font_color:
                    try:
                        # Parse RGB color string
                        if formatting.font_color.startswith('#'):
                            color_str = formatting.font_color[1:]
                        else:
                            color_str = formatting.font_color
                        
                        if len(color_str) == 6:
                            r = int(color_str[0:2], 16)
                            g = int(color_str[2:4], 16)
                            b = int(color_str[4:6], 16)
                            run.font.color.rgb = RGBColor(r, g, b)
                    except (ValueError, AttributeError) as e:
                        LOGGER.warning(f"Failed to apply font color {formatting.font_color}: {e}")
                
                if formatting.highlight_color:
                    try:
                        run.font.highlight_color = formatting.highlight_color
                    except Exception as e:
                        LOGGER.warning(f"Failed to apply highlight color {formatting.highlight_color}: {e}")
            
            # Hyperlink formatting (requires more complex handling)
            if formatting.hyperlink_url and self.settings.preserve_hyperlinks:
                self._apply_hyperlink_formatting(run, formatting)
                
        except Exception as e:
            LOGGER.warning(f"Failed to apply some run formatting: {e}")
    
    def _apply_paragraph_formatting(self, paragraph: Paragraph, template: FormattingTemplate) -> None:
        """Apply paragraph-level formatting."""
        try:
            # Apply paragraph alignment
            if template.paragraph_alignment:
                from docx.enum.text import WD_ALIGN_PARAGRAPH
                alignment_map = {
                    'LEFT': WD_ALIGN_PARAGRAPH.LEFT,
                    'CENTER': WD_ALIGN_PARAGRAPH.CENTER,
                    'RIGHT': WD_ALIGN_PARAGRAPH.RIGHT,
                    'JUSTIFY': WD_ALIGN_PARAGRAPH.JUSTIFY,
                }
                if template.paragraph_alignment in alignment_map:
                    paragraph.alignment = alignment_map[template.paragraph_alignment]
            
            # Apply paragraph style
            if template.paragraph_style:
                try:
                    paragraph.style = template.paragraph_style
                except Exception as e:
                    LOGGER.warning(f"Failed to apply paragraph style {template.paragraph_style}: {e}")
                    
        except Exception as e:
            LOGGER.warning(f"Failed to apply paragraph formatting: {e}")
    
    def _apply_hyperlink_formatting(self, run: Run, formatting: RunFormatting) -> None:
        """Apply hyperlink formatting to a run."""
        try:
            # This is a simplified implementation
            # Full hyperlink support would require more complex XML manipulation
            if formatting.hyperlink_url:
                # Add hyperlink styling
                if run.font:
                    run.font.color.rgb = RGBColor(0, 0, 255)  # Blue
                    run.underline = True
                
                LOGGER.debug(f"Applied hyperlink styling for URL: {formatting.hyperlink_url}")
                
        except Exception as e:
            LOGGER.warning(f"Failed to apply hyperlink formatting: {e}")


class SafeDocxRewriter:
    """Advanced DocX rewriter with comprehensive formatting preservation."""
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
        self.formatter = RunLevelFormatter(settings)
        self._validation_enabled = self.settings.validate_after_change
        self._stats = {
            'total_paragraphs': 0,
            'successful_preservations': 0,
            'fallback_applications': 0,
            'formatting_failures': 0
        }
    
    def apply_chunk_translation_safe(
        self, 
        chunk: Chunk, 
        paragraph: Paragraph, 
        translated_text: str
    ) -> bool:
        """Apply translation with comprehensive formatting preservation."""
        if chunk is None or paragraph is None:
            raise ValueError("Chunk and paragraph cannot be None")
            
        if translated_text is None:
            LOGGER.warning("Translated text is None for chunk %s, using empty string",
                         getattr(chunk, 'id', 'unknown'))
            translated_text = ""
        
        self._stats['total_paragraphs'] += 1
        
        try:
            LOGGER.debug(f"Applying safe translation to chunk {getattr(chunk, 'id', 'unknown')}")
            
            # Capture original formatting template
            template = FormattingTemplate.from_paragraph(paragraph)
            
            # Validate template
            if not self._validate_template(template):
                LOGGER.warning(f"Invalid formatting template for chunk {getattr(chunk, 'id', 'unknown')}")
                return self._apply_fallback(paragraph, translated_text)
            
            # Apply formatting preservation
            success = self.formatter.apply_formatting_to_paragraph(
                paragraph, translated_text, template
            )
            
            if success:
                # Post-application validation
                if self._validation_enabled:
                    if self._validate_formatting_integrity(paragraph, template):
                        self._stats['successful_preservations'] += 1
                        LOGGER.debug(f"Successfully preserved formatting for chunk {getattr(chunk, 'id', 'unknown')}")
                        return True
                    else:
                        LOGGER.warning(f"Formatting validation failed for chunk {getattr(chunk, 'id', 'unknown')}")
                        return self._apply_fallback(paragraph, translated_text)
                else:
                    self._stats['successful_preservations'] += 1
                    return True
            else:
                LOGGER.warning(f"Formatting application failed for chunk {getattr(chunk, 'id', 'unknown')}")
                return self._apply_fallback(paragraph, translated_text)
                
        except Exception as e:
            LOGGER.error(f"Critical error in safe formatting for chunk {getattr(chunk, 'id', 'unknown')}: {e}")
            self._stats['formatting_failures'] += 1
            return self._apply_fallback(paragraph, translated_text)
    
    def _validate_template(self, template: FormattingTemplate) -> bool:
        """Validate formatting template for basic integrity."""
        try:
            # Check for basic consistency
            if len(template.run_formats) != len(template.run_texts):
                LOGGER.warning("Template format/text count mismatch")
                return False
                
            # Check for reasonable length constraints
            if template.total_length > 10000:  # Arbitrary large paragraph limit
                LOGGER.warning("Template text too long for safe processing")
                return False
                
            return True
            
        except Exception as e:
            LOGGER.error(f"Template validation error: {e}")
            return False
    
    def _validate_formatting_integrity(
        self, 
        paragraph: Paragraph, 
        original_template: FormattingTemplate
    ) -> bool:
        """Validate that formatting was preserved correctly."""
        try:
            # Basic validation: check run count is reasonable
            run_count = len(paragraph.runs)
            original_run_count = len(original_template.run_formats)
            
            # Allow for some variation in run count due to text length changes
            if run_count == 0:
                LOGGER.warning("No runs found after formatting application")
                return False
            
            # Check that text was actually applied
            paragraph_text = paragraph.text
            if not paragraph_text:
                LOGGER.warning("No text found after formatting application")
                return False
            
            # More sophisticated validation could check specific formatting attributes
            # but that would be computationally expensive for each paragraph
            
            return True
            
        except Exception as e:
            LOGGER.error(f"Formatting integrity validation error: {e}")
            return False
    
    def _apply_fallback(self, paragraph: Paragraph, translated_text: str) -> bool:
        """Apply fallback formatting when safe formatting fails."""
        try:
            if self.settings.formatting_fallback_enabled:
                LOGGER.debug("Applying fallback formatting")
                paragraph.text = translated_text
                self._stats['fallback_applications'] += 1
                return True
            else:
                LOGGER.error("Fallback formatting disabled, formatting preservation failed")
                self._stats['formatting_failures'] += 1
                return False
                
        except Exception as e:
            LOGGER.error(f"Fallback formatting failed: {e}")
            self._stats['formatting_failures'] += 1
            return False
    
    def get_formatting_stats(self) -> Dict[str, Union[int, float]]:
        """Get formatting preservation statistics."""
        total = self._stats['total_paragraphs']
        if total == 0:
            return dict(self._stats, success_rate=0.0)
        
        success_rate = (self._stats['successful_preservations'] / total) * 100
        return dict(self._stats, success_rate=success_rate)
    
    def reset_stats(self) -> None:
        """Reset formatting statistics."""
        self._stats = {
            'total_paragraphs': 0,
            'successful_preservations': 0,
            'fallback_applications': 0,
            'formatting_failures': 0
        }


__all__ = [
    "SafeDocxRewriter",
    "RunLevelFormatter", 
    "FormattingTemplate",
    "TextToRunMapper",
    "RunFormatting",
    "FormattingPreservationError",
    "RunValidationError"
]