"""Error handling tests for translation pipeline orchestrator."""

from __future__ import annotations

import pytest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from typing import Optional, Mapping

from docx import Document

from src.pipeline.orchestrator import TranslationPipeline
from src.chunking.docx_chunker import DocxChunker
from src.io.docx_loader import DocxLoader
from src.io.docx_writer import DocxPersistence, DocxRewriter
from src.translation.translator import ChunkTranslationService, GptTranslator
from src.config.settings import TranslationSettings


class FailingLoader:
    """Test double that always fails to load documents."""
    
    def load_document(self, path: Path):
        raise RuntimeError("Failed to load document")


class NullReturningLoader:
    """Test double that returns None instead of a document."""
    
    def load_document(self, path: Path):
        return None


class FailingChunker:
    """Test double that always fails to extract chunks."""
    
    def extract_chunks(self, document):
        raise RuntimeError("Failed to extract chunks")


class NullReturningChunker:
    """Test double that returns None instead of chunks."""
    
    def extract_chunks(self, document):
        return None


class FailingTranslationService:
    """Test double that always fails to translate."""
    
    def translate_document(self, document, glossary=None):
        raise RuntimeError("Failed to translate document")


class NullReturningTranslationService:
    """Test double that returns None instead of translations."""
    
    def translate_document(self, document, glossary=None):
        return None


class FailingRewriter:
    """Test double that always fails to apply translations."""
    
    def apply_translations(self, document, translations):
        raise RuntimeError("Failed to apply translations")


class FailingPersistence:
    """Test double that always fails to save documents."""
    
    def save_document(self, document, output_path):
        raise RuntimeError("Failed to save document")


def test_pipeline_handles_non_existent_input_file():
    """Test that pipeline raises FileNotFoundError for non-existent input files."""
    # Provide test translator with API key to avoid initialization error
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock
    
    test_settings = TranslationSettings(openai_api_key="test_key")
    test_translator = GptTranslator(settings=test_settings, client=Mock())
    pipeline = TranslationPipeline(translator=test_translator)
    non_existent_path = Path("/non/existent/path.docx")
    
    with pytest.raises(FileNotFoundError, match="Input document not found"):
        pipeline.run(non_existent_path)


def test_pipeline_handles_loader_failure():
    """Test that pipeline handles document loader failures gracefully."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock
    
    failing_loader = FailingLoader()
    test_settings = TranslationSettings(openai_api_key="test_key")
    test_translator = GptTranslator(settings=test_settings, client=Mock())
    pipeline = TranslationPipeline(loader=failing_loader, translator=test_translator)
    
    # Create a temporary file to avoid FileNotFoundError
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        test_file.write_text("dummy content")
        
        with pytest.raises(RuntimeError, match="Failed to load document"):
            pipeline.run(test_file)


def test_pipeline_handles_loader_returning_none():
    """Test that pipeline handles loader returning None."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock
    
    null_loader = NullReturningLoader()
    test_settings = TranslationSettings(openai_api_key="test_key")
    test_translator = GptTranslator(settings=test_settings, client=Mock())
    pipeline = TranslationPipeline(loader=null_loader, translator=test_translator)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        test_file.write_text("dummy content")
        
        with pytest.raises(RuntimeError, match="Document loader returned None"):
            pipeline.run(test_file)


def test_pipeline_handles_chunker_failure():
    """Test that pipeline handles chunker failures gracefully."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock
    
    failing_chunker = FailingChunker()
    test_settings = TranslationSettings(openai_api_key="test_key")
    test_translator = GptTranslator(settings=test_settings, client=Mock())
    pipeline = TranslationPipeline(chunker=failing_chunker, translator=test_translator)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        with pytest.raises(RuntimeError, match="Failed to extract chunks"):
            pipeline.run(test_file)


def test_pipeline_handles_chunker_returning_none():
    """Test that pipeline handles chunker returning None."""
    null_chunker = NullReturningChunker()
    
    # Create a mock translation service that expects empty chunks
    mock_translation_service = Mock()
    mock_translation_service.translate_document.return_value = {}
    
    pipeline = TranslationPipeline(
        chunker=null_chunker,
        translation_service=mock_translation_service
    )
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        output_path = pipeline.run(test_file)
        
        # Should handle None chunks gracefully by treating as empty list
        assert output_path.exists()
        mock_translation_service.translate_document.assert_called_once()


def test_pipeline_handles_translation_service_failure():
    """Test that pipeline handles translation service failures gracefully."""
    failing_service = FailingTranslationService()
    pipeline = TranslationPipeline(translation_service=failing_service)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        with pytest.raises(RuntimeError, match="Failed to translate document"):
            pipeline.run(test_file)


def test_pipeline_handles_translation_service_returning_none():
    """Test that pipeline handles translation service returning None."""
    null_service = NullReturningTranslationService()
    pipeline = TranslationPipeline(translation_service=null_service)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        output_path = pipeline.run(test_file)
        
        # Should handle None translations gracefully
        assert output_path.exists()


def test_pipeline_handles_rewriter_failure():
    """Test that pipeline handles rewriter failures gracefully."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock

    failing_rewriter = FailingRewriter()
    test_settings = TranslationSettings(openai_api_key="test_key")
    
    # Create a properly structured mock OpenAI client
    mock_client = Mock()
    mock_response = Mock()
    mock_choice = Mock()
    mock_message = Mock()
    mock_message.content = '{"chunk_id": "test_chunk", "translation": "translated content"}'
    mock_choice.message = mock_message
    mock_response.choices = [mock_choice]
    mock_client.chat.completions.create.return_value = mock_response
    
    test_translator = GptTranslator(settings=test_settings, client=mock_client)
    pipeline = TranslationPipeline(rewriter=failing_rewriter, translator=test_translator)

    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        with pytest.raises(RuntimeError, match="Failed to apply translations"):
            pipeline.run(test_file)


def test_pipeline_handles_persistence_failure():
    """Test that pipeline handles persistence failures gracefully."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock

    failing_persistence = FailingPersistence()
    test_settings = TranslationSettings(openai_api_key="test_key")
    
    # Create a properly structured mock OpenAI client
    mock_client = Mock()
    mock_response = Mock()
    mock_choice = Mock()
    mock_message = Mock()
    mock_message.content = '{"chunk_id": "test_chunk", "translation": "translated content"}'
    mock_choice.message = mock_message
    mock_response.choices = [mock_choice]
    mock_client.chat.completions.create.return_value = mock_response
    
    test_translator = GptTranslator(settings=test_settings, client=mock_client)
    pipeline = TranslationPipeline(persistence=failing_persistence, translator=test_translator)

    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        with pytest.raises(RuntimeError, match="Failed to save document"):
            pipeline.run(test_file)


def test_pipeline_chunker_resolution_with_no_chunker_from_service():
    """Test pipeline chunker resolution when translation service has no chunker."""
    
    class ServiceWithoutChunker:
        def translate_document(self, document, glossary=None):
            return {}
    
    service_without_chunker = ServiceWithoutChunker()
    
    # Patch the logger at the pipeline level where it's actually used
    with patch('src.pipeline.orchestrator.get_logger') as mock_logger:
        logger_instance = Mock()
        mock_logger.return_value = logger_instance
        
        pipeline = TranslationPipeline(translation_service=service_without_chunker)
        
        # Should have created a default chunker
        assert pipeline._chunker is not None
        assert isinstance(pipeline._chunker, DocxChunker)
        
        # Should have logged a warning - check if any call was made with the expected message
        logger_instance.warning.assert_called_with(
            "Translation service has no chunker, using default DocxChunker"
        )


def test_pipeline_chunker_resolution_with_service_chunker():
    """Test pipeline chunker resolution when translation service has a chunker."""
    mock_chunker = Mock(spec=DocxChunker)
    
    class ServiceWithChunker:
        def __init__(self):
            self._chunker = mock_chunker
            
        def translate_document(self, document, glossary=None):
            return {}
    
    service_with_chunker = ServiceWithChunker()
    pipeline = TranslationPipeline(translation_service=service_with_chunker)
    
    # Should use the chunker from the service
    assert pipeline._chunker is mock_chunker


def test_pipeline_handles_unexpected_errors_gracefully():
    """Test that pipeline handles unexpected errors and provides context."""
    
    # Create a pipeline that will work through all stages but fail during output path resolution
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock, patch

    test_settings = TranslationSettings(openai_api_key="test_key")
    
    # Create a properly structured mock OpenAI client
    mock_client = Mock()
    mock_response = Mock()
    mock_choice = Mock()
    mock_message = Mock()
    mock_message.content = '{"chunk_id": "body.paragraph[0]", "translation": "translated content"}'
    mock_choice.message = mock_message
    mock_response.choices = [mock_choice]
    mock_client.chat.completions.create.return_value = mock_response
    
    test_translator = GptTranslator(settings=test_settings, client=mock_client)
    pipeline = TranslationPipeline(translator=test_translator)

    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        # Patch the _resolve_output_path method to raise an unexpected error
        with patch.object(pipeline, '_resolve_output_path') as mock_resolve:
            mock_resolve.side_effect = ValueError("Unexpected error during path resolution")
            
            with pytest.raises(RuntimeError, match="Unexpected error in translation pipeline"):
                pipeline.run(test_file)


def test_pipeline_output_path_resolution():
    """Test pipeline output path resolution logic."""
    from src.config.settings import TranslationSettings
    from src.translation.translator import GptTranslator
    from unittest.mock import Mock
    
    test_settings = TranslationSettings(openai_api_key="test_key")
    test_translator = GptTranslator(settings=test_settings, client=Mock())
    pipeline = TranslationPipeline(translator=test_translator)
    
    # Test with explicit output path
    input_path = Path("test.docx")
    explicit_output = Path("output.docx")
    resolved = pipeline._resolve_output_path(input_path, explicit_output)
    assert resolved == explicit_output
    
    # Test with None output path (auto-generate)
    resolved_auto = pipeline._resolve_output_path(input_path, None)
    assert resolved_auto.name == "test_translated.docx"
    assert resolved_auto.parent == input_path.parent
    
    # Test with file without extension
    no_ext_path = Path("test")
    resolved_no_ext = pipeline._resolve_output_path(no_ext_path, None)
    assert resolved_no_ext.name == "test_translated.docx"


def test_pipeline_integration_with_all_error_recovery():
    """Integration test with all error recovery features enabled."""
    
    class RobustTranslationService:
        def __init__(self):
            self.call_count = 0
            
        def translate_document(self, document, glossary=None):
            self.call_count += 1
            # Simulate intermittent failures
            if self.call_count == 1:
                return None  # First call returns None
            return {"test_chunk": "translated_text"}  # Second call succeeds
    
    robust_service = RobustTranslationService()
    pipeline = TranslationPipeline(translation_service=robust_service)
    
    with tempfile.TemporaryDirectory() as temp_dir:
        test_file = Path(temp_dir) / "test.docx"
        doc = Document()
        doc.add_paragraph("Test content")
        doc.save(test_file)
        
        # Should handle None return gracefully and complete successfully
        output_path = pipeline.run(test_file)
        assert output_path.exists()
        assert robust_service.call_count == 1  # Only called once due to None handling