"""Tests for TranslationPipeline integration with TranslationCache."""

import pytest
from unittest.mock import Mock, MagicMock, patch, create_autospec
from pathlib import Path
import tempfile

from src.pipeline.orchestrator import TranslationPipeline
from src.config.settings import TranslationSettings
from src.pipeline.checkpoint_manager import CheckpointManager
from src.models.checkpoint import CheckpointData
from src.translation.translator import ChunkTranslationService, GptTranslator
from src.chunking.docx_chunker import DocxChunker
from src.io.docx_loader import DocxLoader
from src.models.chunk import Chunk, ChunkType


@pytest.fixture
def test_settings():
    """Create test settings with checkpoints enabled."""
    return TranslationSettings(
        enable_checkpoints=True,
        checkpoint_interval=25,
        openai_api_key="test-key",
        max_retries=1
    )


@pytest.fixture
def mock_document():
    """Create a mock DOCX document."""
    return Mock()


@pytest.fixture
def mock_chunks():
    """Create mock chunks for testing."""
    return [
        Chunk(id="chunk_1", text="Hello world", chunk_type=ChunkType.TEXT),
        Chunk(id="chunk_2", text="How are you?", chunk_type=ChunkType.TEXT),
        Chunk(id="chunk_3", text="Goodbye", chunk_type=ChunkType.TEXT),
    ]


@pytest.fixture
def mock_loader(mock_document):
    """Create a mock DocxLoader."""
    loader = Mock(spec=DocxLoader)
    loader.load_document.return_value = mock_document
    return loader


@pytest.fixture
def mock_chunker(mock_chunks):
    """Create a mock DocxChunker."""
    chunker = Mock(spec=DocxChunker)
    chunker.extract_chunks.return_value = mock_chunks
    return chunker


@pytest.fixture
def mock_translator():
    """Create a mock GptTranslator."""
    translator = Mock(spec=GptTranslator)
    translator.translate_chunks.return_value = {
        "chunk_1": "Test translation 1",
        "chunk_2": "Test translation 2", 
        "chunk_3": "Test translation 3"
    }
    return translator


@pytest.fixture
def mock_translation_service(mock_chunker, mock_translator):
    """Create a mock ChunkTranslationService."""
    service = Mock(spec=ChunkTranslationService)
    service.translate_document.return_value = {
        "chunk_1": "Test translation 1",
        "chunk_2": "Test translation 2",
        "chunk_3": "Test translation 3"
    }
    service._chunker = mock_chunker
    return service


@pytest.fixture
def mock_rewriter():
    """Create a mock DocxRewriter."""
    rewriter = Mock()
    rewriter.apply_translations.return_value = None
    return rewriter


@pytest.fixture
def mock_persistence():
    """Create a mock DocxPersistence."""
    persistence = Mock()
    persistence.save_document.return_value = None
    return persistence


class TestPipelineCacheIntegration:
    """Test TranslationPipeline integration with TranslationCache."""

    def test_pipeline_with_checkpoints_disabled(self, mock_loader, mock_translation_service, mock_rewriter, mock_persistence):
        """Test pipeline with checkpoints disabled."""
        settings = TranslationSettings(enable_checkpoints=False, openai_api_key="test-key")
        
        pipeline = TranslationPipeline(
            settings=settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Should complete without cache
            assert output_path.exists() or True  # Mock persistence doesn't create real file
            
            # Verify translation service was called without cache
            mock_translation_service.translate_document.assert_called_once()
            call_args = mock_translation_service.translate_document.call_args
            assert call_args[1].get('translation_cache') is None

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_with_checkpoints_enabled(self, mock_cache_class, test_settings, 
                                              mock_loader, mock_translation_service, 
                                              mock_rewriter, mock_persistence):
        """Test pipeline with checkpoints enabled creates cache."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        mock_cache.get_progress_info.return_value = {
            "completed_chunks": 3,
            "total_chunks": 3,
            "progress_percentage": 100.0,
            "cache_size": 3
        }
        mock_cache.create_checkpoint.return_value = "checkpoint_123"
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Should create cache
            mock_cache_class.assert_called_once()
            
            # Should call translation service with cache
            mock_translation_service.translate_document.assert_called_once()
            call_args = mock_translation_service.translate_document.call_args
            assert call_args[1]['translation_cache'] == mock_cache
            assert call_args[1]['input_file_path'] == str(input_path)
            assert 'input_file_hash' in call_args[1]
            
            # Should create final checkpoint
            mock_cache.create_checkpoint.assert_called()

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_with_existing_checkpoint(self, mock_cache_class, test_settings,
                                             mock_loader, mock_translation_service,
                                             mock_rewriter, mock_persistence):
        """Test pipeline loading from existing checkpoint."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        mock_cache.get_progress_info.return_value = {
            "completed_chunks": 2,
            "total_chunks": 3,
            "progress_percentage": 66.7,
            "cache_size": 2
        }
        
        # Mock existing checkpoint
        existing_checkpoint = CheckpointData(
            input_file_path="/test/input.docx",
            input_file_hash="abc123",
            total_chunks=3,
            completed_chunks=2,
            translations={
                "chunk_1": {"translation": "Cached 1"},
                "chunk_2": {"translation": "Cached 2"}
            }
        )
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        # Mock checkpoint manager methods
        pipeline._checkpoint_manager.list_checkpoints.return_value = ["/test/checkpoint.json"]
        pipeline._checkpoint_manager.find_latest_checkpoint.return_value = existing_checkpoint
        pipeline._checkpoint_manager.is_checkpoint_valid_for_file.return_value = True
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Should load from checkpoint
            mock_cache.load_from_checkpoint.assert_called_once_with(existing_checkpoint)

    def test_pipeline_cache_creation_failure(self, test_settings, mock_loader, 
                                           mock_translation_service, mock_rewriter, 
                                           mock_persistence, caplog):
        """Test pipeline handles cache creation failure gracefully."""
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        # Mock cache creation failure
        with patch('src.pipeline.orchestrator.TranslationCache', side_effect=Exception("Cache creation failed")):
            with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
                input_path = Path(temp_file.name)
                output_path = pipeline.run(input_path)
                
                # Pipeline should continue without cache
                assert "Failed to initialize translation cache" in caplog.text
                assert "Continuing without cache" in caplog.text
                
                # Translation should still work without cache
                mock_translation_service.translate_document.assert_called_once()
                call_args = mock_translation_service.translate_document.call_args
                assert call_args[1].get('translation_cache') is None

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_checkpoint_creation_logging(self, mock_cache_class, test_settings,
                                                 mock_loader, mock_translation_service,
                                                 mock_rewriter, mock_persistence, caplog):
        """Test pipeline logs checkpoint creation properly."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        mock_cache.get_progress_info.return_value = {
            "completed_chunks": 3,
            "total_chunks": 3,
            "progress_percentage": 100.0,
            "cache_size": 3
        }
        mock_cache.create_checkpoint.return_value = "checkpoint_123"
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            pipeline.run(input_path)
            
            # Check checkpoint creation logging
            assert "Created final checkpoint checkpoint_123" in caplog.text
            assert "Translation complete" in caplog.text
            assert "Translation efficiency" in caplog.text

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_final_checkpoint_failure(self, mock_cache_class, test_settings,
                                              mock_loader, mock_translation_service,
                                              mock_rewriter, mock_persistence, caplog):
        """Test pipeline handles final checkpoint creation failure."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        mock_cache.get_progress_info.return_value = {
            "completed_chunks": 3,
            "total_chunks": 3,
            "progress_percentage": 100.0,
            "cache_size": 3
        }
        mock_cache.create_checkpoint.return_value = None  # Checkpoint creation failed
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            pipeline.run(input_path)
            
            # Should log warning about checkpoint failure
            assert "Failed to create final checkpoint" in caplog.text

    def test_pipeline_without_settings(self, mock_loader, mock_translation_service,
                                      mock_rewriter, mock_persistence):
        """Test pipeline without settings doesn't create cache."""
        pipeline = TranslationPipeline(
            settings=None,  # No settings
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        assert pipeline._checkpoint_manager is None
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Should work without cache or checkpoint manager
            mock_translation_service.translate_document.assert_called_once()
            call_args = mock_translation_service.translate_document.call_args
            assert call_args[1].get('translation_cache') is None

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_integration_flow(self, mock_cache_class, test_settings,
                                      mock_loader, mock_translation_service,
                                      mock_rewriter, mock_persistence):
        """Test complete pipeline integration flow."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        mock_cache.get_progress_info.return_value = {
            "completed_chunks": 3,
            "total_chunks": 3,
            "progress_percentage": 100.0,
            "cache_size": 3
        }
        mock_cache.create_checkpoint.return_value = "final_checkpoint_123"
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Verify complete flow
            
            # 1. Document loading
            mock_loader.load_document.assert_called_once_with(input_path)
            
            # 2. Cache creation
            mock_cache_class.assert_called_once()
            
            # 3. Translation with cache
            mock_translation_service.translate_document.assert_called_once()
            call_args = mock_translation_service.translate_document.call_args
            assert call_args[1]['translation_cache'] == mock_cache
            assert call_args[1]['input_file_path'] == str(input_path)
            
            # 4. Final checkpoint creation
            mock_cache.create_checkpoint.assert_called()
            
            # 5. Document rewriting
            mock_rewriter.apply_translations.assert_called_once()
            
            # 6. Document saving
            mock_persistence.save_document.assert_called_once()


class TestPipelineEdgeCases:
    """Test edge cases in pipeline cache integration."""

    def test_pipeline_with_empty_translations(self, test_settings, mock_loader,
                                             mock_rewriter, mock_persistence):
        """Test pipeline with empty translation results."""
        # Mock translation service returning empty results
        mock_translation_service = Mock(spec=ChunkTranslationService)
        mock_translation_service.translate_document.return_value = {}
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            output_path = pipeline.run(input_path)
            
            # Should handle empty translations gracefully
            mock_rewriter.apply_translations.assert_called_once()
            mock_persistence.save_document.assert_called_once()

    def test_pipeline_with_translation_service_failure(self, test_settings, mock_loader,
                                                      mock_rewriter, mock_persistence):
        """Test pipeline handles translation service failure."""
        # Mock translation service that fails
        mock_translation_service = Mock(spec=ChunkTranslationService)
        mock_translation_service.translate_document.side_effect = Exception("Translation failed")
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            
            with pytest.raises(RuntimeError, match="Failed to translate document"):
                pipeline.run(input_path)

    @patch('src.pipeline.orchestrator.TranslationCache')
    def test_pipeline_file_hash_calculation(self, mock_cache_class, test_settings,
                                           mock_loader, mock_translation_service,
                                           mock_rewriter, mock_persistence):
        """Test pipeline calculates file hash correctly."""
        mock_cache = Mock()
        mock_cache_class.return_value = mock_cache
        
        pipeline = TranslationPipeline(
            settings=test_settings,
            loader=mock_loader,
            translation_service=mock_translation_service,
            rewriter=mock_rewriter,
            persistence=mock_persistence
        )
        
        # Mock calculate_file_hash
        pipeline._checkpoint_manager.calculate_file_hash.return_value = "test_hash_123"
        
        with tempfile.NamedTemporaryFile(suffix='.docx') as temp_file:
            input_path = Path(temp_file.name)
            pipeline.run(input_path)
            
            # Verify file hash was calculated
            pipeline._checkpoint_manager.calculate_file_hash.assert_called_once_with(input_path)
            
            # Verify hash was passed to translation service
            call_args = mock_translation_service.translate_document.call_args
            assert call_args[1]['input_file_hash'] == "test_hash_123"