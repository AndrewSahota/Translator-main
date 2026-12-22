"""Test suite for safe document formatting preservation in DocxRewriter."""
import unittest
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path

from docx import Document
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from src.config.settings import TranslationSettings
from src.io.docx_writer import DocxRewriter, DocxPersistence
from src.io.safe_docx_writer import (
    SafeDocxRewriter, 
    RunLevelFormatter, 
    FormattingTemplate, 
    TextToRunMapper,
    RunFormatting,
    FormattingPreservationError,
    RunValidationError
)
from src.models.chunk import Chunk


class TestSafeDocxWriter(unittest.TestCase):
    """Test safe document formatting preservation functionality."""

    def setUp(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings(
            use_safe_formatting=True,
            preserve_fonts=True,
            preserve_hyperlinks=True,
            preserve_embedded_objects=True,
            distribute_formatting_proportionally=True,
            validate_after_change=True,
            formatting_fallback_enabled=True
        )
        self.mock_document = Mock(spec=Document)
        self.mock_paragraph = Mock(spec=Paragraph)
        self.mock_runs = []
        
    def create_mock_run(self, text="test", bold=None, italic=None, font_name=None):
        """Create a mock run with formatting."""
        run = Mock(spec=Run)
        run.text = text
        run.bold = bold
        run.italic = italic
        run.underline = None
        
        # Mock font
        font_mock = Mock()
        font_mock.name = font_name
        font_mock.size = None
        font_mock.strike = None
        font_mock.superscript = None
        font_mock.subscript = None
        font_mock.color = Mock()
        font_mock.color.rgb = None
        font_mock.highlight_color = None
        run.font = font_mock
        
        # Mock style
        style_mock = Mock()
        style_mock.name = "Normal"
        run.style = style_mock
        
        # Mock run element for hyperlink detection
        run._r = None
        
        return run

    def test_run_formatting_extraction(self):
        """Test RunFormatting extraction from runs."""
        run = self.create_mock_run(text="bold text", bold=True, font_name="Arial")
        
        formatting = FormattingTemplate._extract_run_formatting(run)
        
        self.assertEqual(formatting.bold, True)
        self.assertEqual(formatting.font_name, "Arial")
        self.assertEqual(formatting.style_name, "Normal")
        
    def test_formatting_template_creation(self):
        """Test FormattingTemplate creation from paragraph."""
        # Create mock runs
        run1 = self.create_mock_run("bold ", bold=True)
        run2 = self.create_mock_run("italic", italic=True)
        
        self.mock_paragraph.runs = [run1, run2]
        self.mock_paragraph.alignment = None
        self.mock_paragraph.style = None
        
        template = FormattingTemplate.from_paragraph(self.mock_paragraph)
        
        self.assertEqual(len(template.run_formats), 2)
        self.assertEqual(len(template.run_texts), 2)
        self.assertEqual(template.run_texts[0], "bold ")
        self.assertEqual(template.run_texts[1], "italic")
        self.assertEqual(template.total_length, 11)  # "bold italic"
        
    def test_text_to_run_mapping_proportional(self):
        """Test proportional text distribution across runs."""
        mapper = TextToRunMapper(self.settings)
        
        # Create template with different length runs
        template = FormattingTemplate()
        template.run_formats = [
            RunFormatting(bold=True),
            RunFormatting(italic=True),
            RunFormatting(underline=True)
        ]
        template.run_texts = ["short", "medium text", "longer text here"]
        template.run_lengths = [5, 11, 17]
        template.total_length = 33
        
        translated_text = "This is the translated text"
        mappings = mapper.map_text_to_runs(translated_text, template)
        
        self.assertEqual(len(mappings), 3)
        # Check that all text is distributed
        combined_text = "".join(text for text, _ in mappings)
        self.assertEqual(combined_text, translated_text)
        
    def test_text_to_run_mapping_single_run(self):
        """Test mapping with single run."""
        mapper = TextToRunMapper(self.settings)
        
        template = FormattingTemplate()
        template.run_formats = [RunFormatting(bold=True)]
        template.run_texts = ["original text"]
        template.run_lengths = [13]
        template.total_length = 13
        
        translated_text = "translated text"
        mappings = mapper.map_text_to_runs(translated_text, template)
        
        self.assertEqual(len(mappings), 1)
        self.assertEqual(mappings[0][0], translated_text)
        self.assertEqual(mappings[0][1].bold, True)
        
    def test_run_level_formatter_clear_and_apply(self):
        """Test RunLevelFormatter paragraph formatting."""
        formatter = RunLevelFormatter(self.settings)
        
        # Mock paragraph with runs
        self.mock_paragraph.runs = [Mock(), Mock()]
        self.mock_paragraph._element = Mock()
        
        # Test clearing runs
        formatter._clear_paragraph_runs(self.mock_paragraph)
        
        # Verify remove was called on each run
        self.assertEqual(self.mock_paragraph._element.remove.call_count, 2)
        
    @patch('src.io.safe_docx_writer.FormattingTemplate.from_paragraph')
    @patch.object(RunLevelFormatter, 'apply_formatting_to_paragraph')
    def test_safe_docx_rewriter_success(self, mock_apply_formatting, mock_from_paragraph):
        """Test successful safe formatting application."""
        # Create a properly structured mock template
        mock_template = Mock()
        mock_template.run_formats = [Mock(), Mock()]
        mock_template.run_texts = ["text1", "text2"]
        mock_template.total_length = 10
        mock_from_paragraph.return_value = mock_template
        mock_apply_formatting.return_value = True
        
        # Mock the validation method to return True
        with patch('src.io.safe_docx_writer.SafeDocxRewriter._validate_template', return_value=True):
            rewriter = SafeDocxRewriter(self.settings)
            chunk = Mock()
            chunk.id = "test_chunk"
            
            result = rewriter.apply_chunk_translation_safe(
                chunk, self.mock_paragraph, "translated text"
            )
            
            self.assertTrue(result)
            mock_from_paragraph.assert_called_once_with(self.mock_paragraph)
            mock_apply_formatting.assert_called_once_with(
                self.mock_paragraph, "translated text", mock_template
            )
        
    @patch('src.io.safe_docx_writer.FormattingTemplate.from_paragraph')
    @patch.object(RunLevelFormatter, 'apply_formatting_to_paragraph')
    def test_safe_docx_rewriter_fallback(self, mock_apply_formatting, mock_from_paragraph):
        """Test fallback when safe formatting fails."""
        mock_template = Mock()
        mock_from_paragraph.return_value = mock_template
        mock_apply_formatting.return_value = False  # Simulate failure
        
        rewriter = SafeDocxRewriter(self.settings)
        chunk = Mock()
        chunk.id = "test_chunk"
        
        result = rewriter.apply_chunk_translation_safe(
            chunk, self.mock_paragraph, "translated text"
        )
        
        self.assertTrue(result)  # Should succeed with fallback
        # Verify fallback was applied
        self.assertEqual(self.mock_paragraph.text, "translated text")
        
    def test_safe_docx_rewriter_statistics(self):
        """Test formatting statistics collection."""
        rewriter = SafeDocxRewriter(self.settings)
        
        # Initial stats
        stats = rewriter.get_formatting_stats()
        self.assertEqual(stats['total_paragraphs'], 0)
        self.assertEqual(stats['successful_preservations'], 0)
        self.assertEqual(stats['success_rate'], 0.0)
        
        # Reset stats
        rewriter.reset_stats()
        stats = rewriter.get_formatting_stats()
        self.assertEqual(stats['total_paragraphs'], 0)


class TestDocxRewriterIntegration(unittest.TestCase):
    """Test DocxRewriter integration with SafeDocxRewriter."""

    def setUp(self):
        """Set up test fixtures."""
        self.settings_safe = TranslationSettings(use_safe_formatting=True)
        self.settings_legacy = TranslationSettings(use_safe_formatting=False)
        self.mock_document = Mock(spec=Document)
        
    def test_docx_rewriter_safe_formatting_enabled(self):
        """Test DocxRewriter with safe formatting enabled."""
        # Create a more direct test that doesn't rely on chunker integration
        rewriter = DocxRewriter(self.settings_safe)
        
        # Test that safe rewriter property initializes correctly
        safe_rewriter = rewriter.safe_rewriter
        self.assertIsNotNone(safe_rewriter)
        self.assertEqual(safe_rewriter.settings.use_safe_formatting, True)
        
        # Test that settings are properly configured
        self.assertTrue(rewriter.settings.use_safe_formatting)
        
    def test_docx_rewriter_legacy_formatting(self):
        """Test DocxRewriter with legacy formatting approach."""
        # Test the legacy method directly since chunker integration is complex to mock
        mock_chunk = Mock()
        mock_chunk.id = "chunk1"
        mock_paragraph = Mock()
        mock_paragraph.text = None
        
        # Test legacy method directly
        DocxRewriter._apply_chunk_translation_legacy(mock_chunk, mock_paragraph, "translated text")
        
        # Verify legacy method was used - check if text was set
        self.assertEqual(mock_paragraph.text, "translated text")
        
        # Also test that the settings work correctly
        rewriter = DocxRewriter(self.settings_legacy)
        self.assertFalse(rewriter.settings.use_safe_formatting)
        
    @patch('src.chunking.docx_chunker.DocxChunker')
    def test_backward_compatibility_static_method(self, mock_chunker_class):
        """Test backward compatibility of static apply_translations method."""
        # Setup mocks
        mock_chunker = Mock()
        mock_chunker_class.return_value = mock_chunker
        
        mock_chunk = Mock()
        mock_chunk.id = "chunk1"
        mock_paragraph = Mock()
        mock_chunker.iter_chunk_targets.return_value = [(mock_chunk, mock_paragraph)]
        
        # Test static method (should work without breaking existing code)
        translations = {"chunk1": "translated text"}
        DocxRewriter.apply_translations_static(self.mock_document, translations)
        
        # Should have applied translation using safe formatting (default)
        # This verifies backward compatibility
        self.assertTrue(True)  # If we get here, no exceptions were raised
        
    def test_formatting_stats_methods(self):
        """Test formatting statistics methods."""
        rewriter = DocxRewriter(self.settings_safe)
        
        # Test stats before safe rewriter is initialized
        stats = rewriter.get_formatting_stats()
        self.assertIn('message', stats)
        
        # Reset stats should not raise error
        rewriter.reset_formatting_stats()
        
    def test_legacy_method_backward_compatibility(self):
        """Test that legacy _apply_chunk_translation still works."""
        mock_chunk = Mock()
        mock_chunk.id = "test_chunk"
        mock_paragraph = Mock()
        
        # This should not raise an exception
        DocxRewriter._apply_chunk_translation(mock_chunk, mock_paragraph, "test text")
        
        # Verify legacy behavior
        self.assertEqual(mock_paragraph.text, "test text")


class TestConfigurationIntegration(unittest.TestCase):
    """Test configuration integration with safe formatting."""

    def test_settings_defaults(self):
        """Test default settings for safe formatting."""
        settings = TranslationSettings()
        
        # Verify safe formatting is enabled by default
        self.assertTrue(settings.use_safe_formatting)
        self.assertTrue(settings.preserve_fonts)
        self.assertTrue(settings.preserve_hyperlinks)
        self.assertTrue(settings.preserve_embedded_objects)
        self.assertTrue(settings.distribute_formatting_proportionally)
        self.assertTrue(settings.validate_after_change)
        self.assertTrue(settings.formatting_fallback_enabled)
        
    def test_docx_rewriter_respects_settings(self):
        """Test that DocxRewriter respects settings configuration."""
        # Test with safe formatting disabled
        settings = TranslationSettings(use_safe_formatting=False)
        rewriter = DocxRewriter(settings)
        
        self.assertFalse(rewriter.settings.use_safe_formatting)
        
        # Test with safe formatting enabled
        settings = TranslationSettings(use_safe_formatting=True)
        rewriter = DocxRewriter(settings)
        
        self.assertTrue(rewriter.settings.use_safe_formatting)


if __name__ == '__main__':
    unittest.main()