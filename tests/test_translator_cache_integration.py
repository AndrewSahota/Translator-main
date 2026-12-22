"""Tests for GptTranslator integration with TranslationCache."""

import pytest
from unittest.mock import Mock, MagicMock, patch
from typing import Dict, List

from src.translation.translator import GptTranslator, ChunkTranslationService, TranslationResult
from src.translation.translation_cache import TranslationCache
from src.config.settings import TranslationSettings
from src.pipeline.checkpoint_manager import CheckpointManager
from src.models.chunk import Chunk, ChunkType
from src.chunking.docx_chunker import DocxChunker


@pytest.fixture
def mock_openai_client():
    """Create a mock OpenAI client."""
    client = Mock()
    response_mock = Mock()
    response_mock.choices = [Mock()]
    response_mock.choices[0].message.content = '{"chunk_id": "test_chunk", "translation": "Test translation"}'
    client.chat.completions.create.return_value = response_mock
    return client


@pytest.fixture
def mock_checkpoint_manager():
    """Create a mock CheckpointManager."""
    manager = Mock(spec=CheckpointManager)
    manager.save_checkpoint.return_value = "/test/checkpoint.json"
    return manager


@pytest.fixture
def test_settings():
    """Create test settings."""
    return TranslationSettings(
        enable_checkpoints=True,
        checkpoint_interval=3,  # Small interval for testing
        openai_api_key="test-key",
        max_retries=1
    )


@pytest.fixture
def translation_cache(mock_checkpoint_manager, test_settings):
    """Create a TranslationCache instance for testing."""
    return TranslationCache(mock_checkpoint_manager, test_settings)


@pytest.fixture
def translator(mock_openai_client, test_settings):
    """Create a GptTranslator instance for testing."""
    return GptTranslator(
        settings=test_settings,
        client=mock_openai_client
    )


@pytest.fixture
def test_chunks():
    """Create test chunks for translation."""
    return [
        Chunk(id="chunk_1", text="Hello world", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[0]")),
        Chunk(id="chunk_2", text="How are you?", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[1]")),
        Chunk(id="chunk_3", text="Goodbye", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[2]")),
        Chunk(id="chunk_4", text="Thank you", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[3]")),
        Chunk(id="chunk_5", text="See you later", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[4]")),
    ]


class TestTranslatorCacheIntegration:
    """Test GptTranslator integration with TranslationCache."""

    def test_translate_chunks_without_cache(self, translator, test_chunks):
        """Test translate_chunks without cache behaves normally."""
        results = translator.translate_chunks(test_chunks)
        
        assert len(results) == len(test_chunks)
        assert all(chunk.id in results for chunk in test_chunks)

    def test_translate_chunks_with_empty_cache(self, translator, test_chunks, translation_cache):
        """Test translate_chunks with empty cache."""
        results = translator.translate_chunks(
            test_chunks, 
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) == len(test_chunks)
        
        # Verify all translations were added to cache
        for chunk in test_chunks:
            assert translation_cache.has_translation(chunk.id)
        
        assert translation_cache.get_completed_count() == len(test_chunks)

    def test_translate_chunks_with_cached_translations(self, translator, test_chunks, translation_cache):
        """Test translate_chunks with some cached translations."""
        # Pre-populate cache with some translations
        translation_cache.add_translation("chunk_1", {
            "translation": "Cached translation 1",
            "tokens_used": 50,
            "retry_count": 0
        })
        translation_cache.add_translation("chunk_3", {
            "translation": "Cached translation 3",
            "tokens_used": 60,
            "retry_count": 0
        })
        
        # Mock should only be called for non-cached chunks
        results = translator.translate_chunks(
            test_chunks,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) == len(test_chunks)
        
        # Check cached translations were used
        assert results["chunk_1"] == "Cached translation 1"
        assert results["chunk_3"] == "Cached translation 3"
        
        # Check new translations were generated and cached
        assert results["chunk_2"] == "Test translation"  # From mock
        assert translation_cache.has_translation("chunk_2")

    def test_checkpoint_creation_during_translation(self, translator, test_chunks, translation_cache, mock_checkpoint_manager):
        """Test checkpoint creation during translation process."""
        results = translator.translate_chunks(
            test_chunks,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) == len(test_chunks)
        
        # Should have created at least one checkpoint (interval is 3)
        assert mock_checkpoint_manager.save_checkpoint.call_count >= 1

    def test_checkpoint_creation_without_file_info(self, translator, test_chunks, translation_cache, mock_checkpoint_manager):
        """Test translation without file info doesn't create checkpoints."""
        results = translator.translate_chunks(
            test_chunks,
            translation_cache=translation_cache
            # No input_file_path or input_file_hash
        )
        
        assert len(results) == len(test_chunks)
        
        # No checkpoints should be created without file info
        mock_checkpoint_manager.save_checkpoint.assert_not_called()

    def test_translation_with_non_translatable_chunks(self, translator, translation_cache):
        """Test translation with non-translatable chunks."""
        chunks = [
            Chunk(id="chunk_1", text="Hello", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[0]")),
            Chunk(id="chunk_2", text="", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[1]")),  # Empty text
            Chunk(id="chunk_3", text="World", chunk_type=ChunkType.IMAGE, location_path=("body", "image[0]")),  # Image type
            Chunk(id="chunk_4", text="Goodbye", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[2]")),
        ]
        
        results = translator.translate_chunks(
            chunks,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        # Only translatable chunks should be in results
        assert "chunk_1" in results
        assert "chunk_2" not in results
        assert "chunk_3" not in results
        assert "chunk_4" in results
        
        # Cache should only contain translatable chunks
        assert translation_cache.has_translation("chunk_1")
        assert not translation_cache.has_translation("chunk_2")
        assert not translation_cache.has_translation("chunk_3")
        assert translation_cache.has_translation("chunk_4")

    def test_cache_efficiency_logging(self, translator, test_chunks, translation_cache, caplog):
        """Test cache efficiency logging."""
        # Pre-populate cache
        translation_cache.add_translation("chunk_1", {
            "translation": "Cached translation",
            "tokens_used": 50
        })
        
        results = translator.translate_chunks(
            test_chunks,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) == len(test_chunks)
        
        # Check that efficiency logging occurred
        assert "cache hits" in caplog.text
        assert "new translations" in caplog.text
        assert "total progress" in caplog.text


class TestChunkTranslationServiceIntegration:
    """Test ChunkTranslationService integration with cache."""

    @pytest.fixture
    def mock_chunker(self, test_chunks):
        """Create a mock DocxChunker."""
        chunker = Mock(spec=DocxChunker)
        chunker.extract_chunks.return_value = test_chunks
        return chunker

    @pytest.fixture
    def translation_service(self, mock_chunker, translator):
        """Create ChunkTranslationService for testing."""
        return ChunkTranslationService(mock_chunker, translator)

    def test_translate_document_with_cache(self, translation_service, translation_cache):
        """Test document translation with cache."""
        mock_document = Mock()
        
        results = translation_service.translate_document(
            mock_document,
            glossary=None,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) > 0
        assert translation_cache.get_completed_count() > 0

    def test_translate_document_cache_persistence(self, translation_service, translation_cache, test_chunks):
        """Test that cache persists translations correctly."""
        mock_document = Mock()
        
        # First translation run
        results1 = translation_service.translate_document(
            mock_document,
            glossary=None,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        # Second run should use cached results
        results2 = translation_service.translate_document(
            mock_document,
            glossary=None,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert results1 == results2
        # Completed count should not increase on second run
        assert translation_cache.get_completed_count() == len(test_chunks)


class TestCacheIntegrationEdgeCases:
    """Test edge cases in cache integration."""

    def test_translation_failure_with_cache(self, test_settings, translation_cache):
        """Test translation failure handling with cache."""
        # Mock translator that fails
        mock_client = Mock()
        mock_client.chat.completions.create.side_effect = Exception("API Error")
        
        translator = GptTranslator(
            settings=test_settings,
            client=mock_client
        )
        
        chunks = [Chunk(id="chunk_1", text="Hello", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[0]"))]
        
        with pytest.raises(Exception):
            translator.translate_chunks(
                chunks,
                translation_cache=translation_cache,
                input_file_path="/test/input.docx",
                input_file_hash="abc123"
            )
        
        # Cache should remain empty after failure
        assert translation_cache.get_completed_count() == 0

    def test_partial_translation_with_cache(self, translator, translation_cache):
        """Test partial translation completion with cache."""
        chunks = [
            Chunk(id="chunk_1", text="Hello", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[0]")),
            Chunk(id="chunk_2", text="", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[1]")),  # Non-translatable
            Chunk(id="chunk_3", text="World", chunk_type=ChunkType.PARAGRAPH, location_path=("body", "paragraph[2]")),
        ]
        
        results = translator.translate_chunks(
            chunks,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        # Only translatable chunks should be completed
        assert len(results) == 2  # chunk_1 and chunk_3
        assert translation_cache.get_completed_count() == 2

    def test_cache_integration_with_glossary(self, translator, test_chunks, translation_cache):
        """Test cache integration with glossary."""
        glossary = {"Hello": "नमस्ते", "world": "संसार"}
        
        results = translator.translate_chunks(
            test_chunks,
            glossary=glossary,
            translation_cache=translation_cache,
            input_file_path="/test/input.docx",
            input_file_hash="abc123"
        )
        
        assert len(results) == len(test_chunks)
        assert translation_cache.get_completed_count() == len(test_chunks)

    def test_cache_thread_safety_during_translation(self, translator, translation_cache):
        """Test cache thread safety during concurrent translations."""
        import threading
        
        def translate_batch(start_id, count):
            chunks = [
                Chunk(id=f"chunk_{start_id + i}", text=f"Text {start_id + i}", chunk_type=ChunkType.PARAGRAPH,
                      location_path=("body", f"paragraph[{start_id + i}]"))
                for i in range(count)
            ]
            return translator.translate_chunks(
                chunks,
                translation_cache=translation_cache,
                input_file_path="/test/input.docx",
                input_file_hash="abc123"
            )
        
        threads = []
        results = []
        
        # Create multiple translation threads
        for i in range(3):
            thread = threading.Thread(target=lambda i=i: results.append(translate_batch(i * 10, 5)))
            threads.append(thread)
            thread.start()
        
        for thread in threads:
            thread.join()
        
        # All translations should be completed and cached
        assert translation_cache.get_completed_count() == 15
        assert len(translation_cache) == 15