"""Tests for TranslationCache functionality."""

import pytest
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime
import threading
import time

from src.translation.translation_cache import TranslationCache
from src.config.settings import TranslationSettings
from src.pipeline.checkpoint_manager import CheckpointManager
from src.models.checkpoint import CheckpointData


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
        checkpoint_interval=25,
        checkpoint_max_files=10
    )


@pytest.fixture
def translation_cache(mock_checkpoint_manager, test_settings):
    """Create a TranslationCache instance for testing."""
    return TranslationCache(mock_checkpoint_manager, test_settings)


class TestTranslationCache:
    """Test TranslationCache functionality."""

    def test_initialization(self, translation_cache):
        """Test TranslationCache initialization."""
        assert translation_cache.get_completed_count() == 0
        assert translation_cache._total_chunks == 0
        assert translation_cache._last_checkpoint_count == 0
        assert len(translation_cache) == 0
        
    def test_initialization_without_checkpoints(self, mock_checkpoint_manager):
        """Test TranslationCache initialization with checkpoints disabled."""
        settings = TranslationSettings(enable_checkpoints=False)
        cache = TranslationCache(mock_checkpoint_manager, settings)
        
        assert not cache._checkpoint_creation_enabled
        assert not cache.should_create_checkpoint()

    def test_add_translation(self, translation_cache):
        """Test adding translations to cache."""
        translation_result = {
            "translation": "Test translation",
            "tokens_used": 100,
            "retry_count": 0
        }
        
        translation_cache.add_translation("chunk_1", translation_result)
        
        assert translation_cache.get_completed_count() == 1
        assert translation_cache.has_translation("chunk_1")
        assert len(translation_cache) == 1
        
        cached = translation_cache.get_translation("chunk_1")
        assert cached["chunk_id"] == "chunk_1"
        assert cached["translation"] == "Test translation"
        assert cached["metadata"]["tokens_used"] == 100

    def test_add_duplicate_translation(self, translation_cache):
        """Test adding duplicate translation doesn't increment count."""
        translation_result = {"translation": "Test translation", "tokens_used": 100}
        
        translation_cache.add_translation("chunk_1", translation_result)
        initial_count = translation_cache.get_completed_count()
        
        # Add same chunk again
        translation_cache.add_translation("chunk_1", {"translation": "Updated", "tokens_used": 150})
        
        assert translation_cache.get_completed_count() == initial_count
        cached = translation_cache.get_translation("chunk_1")
        assert cached["translation"] == "Updated"

    def test_get_nonexistent_translation(self, translation_cache):
        """Test getting non-existent translation returns None."""
        assert translation_cache.get_translation("nonexistent") is None
        assert not translation_cache.has_translation("nonexistent")
        assert "nonexistent" not in translation_cache

    def test_set_total_chunks(self, translation_cache):
        """Test setting total chunks."""
        translation_cache.set_total_chunks(100)
        
        progress_info = translation_cache.get_progress_info()
        assert progress_info["total_chunks"] == 100

    def test_should_create_checkpoint(self, translation_cache, test_settings):
        """Test checkpoint creation logic."""
        translation_cache.set_total_chunks(100)
        
        # Should not create checkpoint initially
        assert not translation_cache.should_create_checkpoint()
        
        # Add translations up to checkpoint interval
        for i in range(test_settings.checkpoint_interval):
            translation_cache.add_translation(f"chunk_{i}", {"translation": f"Translation {i}"})
        
        # Should create checkpoint now
        assert translation_cache.should_create_checkpoint()

    def test_create_checkpoint(self, translation_cache, mock_checkpoint_manager):
        """Test checkpoint creation."""
        translation_cache.set_total_chunks(50)
        translation_cache.add_translation("chunk_1", {"translation": "Test"})
        
        checkpoint_id = translation_cache.create_checkpoint(
            "/test/input.docx", 
            "abc123hash"
        )
        
        assert checkpoint_id is not None
        mock_checkpoint_manager.save_checkpoint.assert_called_once()
        
        # Check that last checkpoint count was updated
        assert translation_cache._last_checkpoint_count == 1

    def test_create_checkpoint_disabled(self, mock_checkpoint_manager):
        """Test checkpoint creation when disabled."""
        settings = TranslationSettings(enable_checkpoints=False)
        cache = TranslationCache(mock_checkpoint_manager, settings)
        
        checkpoint_id = cache.create_checkpoint("/test/input.docx", "abc123hash")
        
        assert checkpoint_id is None
        mock_checkpoint_manager.save_checkpoint.assert_not_called()

    def test_create_checkpoint_failure(self, translation_cache, mock_checkpoint_manager):
        """Test checkpoint creation failure handling."""
        mock_checkpoint_manager.save_checkpoint.side_effect = Exception("Save failed")
        
        checkpoint_id = translation_cache.create_checkpoint("/test/input.docx", "abc123hash")
        
        assert checkpoint_id is None

    def test_get_progress_info(self, translation_cache):
        """Test getting progress information."""
        translation_cache.set_total_chunks(100)
        translation_cache.add_translation("chunk_1", {"translation": "Test"})
        
        progress_info = translation_cache.get_progress_info()
        
        assert progress_info["completed_chunks"] == 1
        assert progress_info["total_chunks"] == 100
        assert progress_info["remaining_chunks"] == 99
        assert progress_info["progress_percentage"] == 1.0
        assert progress_info["cache_size"] == 1
        assert progress_info["checkpoint_enabled"] is True

    def test_get_cache_hit_rate(self, translation_cache):
        """Test cache hit rate calculation."""
        translation_cache.add_translation("chunk_1", {"translation": "Test1"})
        translation_cache.add_translation("chunk_2", {"translation": "Test2"})
        
        hit_rate = translation_cache.get_cache_hit_rate(10)  # 2 hits out of 10 requests
        assert hit_rate == 20.0
        
        # Test with zero requests
        hit_rate = translation_cache.get_cache_hit_rate(0)
        assert hit_rate == 0.0

    def test_clear_cache(self, translation_cache):
        """Test cache clearing."""
        translation_cache.set_total_chunks(50)
        translation_cache.add_translation("chunk_1", {"translation": "Test1"})
        translation_cache.add_translation("chunk_2", {"translation": "Test2"})
        
        assert len(translation_cache) == 2
        assert translation_cache.get_completed_count() == 2
        
        translation_cache.clear_cache()
        
        assert len(translation_cache) == 0
        assert translation_cache.get_completed_count() == 0
        assert translation_cache._last_checkpoint_count == 0

    def test_load_from_checkpoint(self, translation_cache, test_settings):
        """Test loading cache from checkpoint data."""
        checkpoint_data = CheckpointData(
            input_file_path="/test/input.docx",
            input_file_hash="abc123",
            total_chunks=100,
            completed_chunks=50,
            translations={
                "chunk_1": {"translation": "Test1"},
                "chunk_2": {"translation": "Test2"}
            }
        )
        
        translation_cache.load_from_checkpoint(checkpoint_data)
        
        assert translation_cache.get_completed_count() == 50
        assert translation_cache._total_chunks == 100
        assert translation_cache._last_checkpoint_count == 50
        assert len(translation_cache) == 2
        assert translation_cache.has_translation("chunk_1")

    def test_thread_safety(self, translation_cache):
        """Test thread safety of cache operations."""
        translation_cache.set_total_chunks(100)
        
        def add_translations(start_id, count):
            for i in range(count):
                translation_cache.add_translation(f"chunk_{start_id + i}", {"translation": f"Test {start_id + i}"})
        
        # Create multiple threads to add translations concurrently
        threads = []
        for i in range(5):
            thread = threading.Thread(target=add_translations, args=(i * 10, 10))
            threads.append(thread)
            thread.start()
        
        # Wait for all threads to complete
        for thread in threads:
            thread.join()
        
        # Verify all translations were added correctly
        assert translation_cache.get_completed_count() == 50
        assert len(translation_cache) == 50

    def test_settings_snapshot_creation(self, translation_cache, test_settings):
        """Test settings snapshot creation."""
        snapshot = translation_cache._create_settings_snapshot()
        
        assert snapshot["checkpoint_interval"] == test_settings.checkpoint_interval
        assert snapshot["enable_checkpoints"] == test_settings.enable_checkpoints
        assert snapshot["max_retries"] == test_settings.max_retries
        assert "gpt5_model" in snapshot

    def test_checkpoint_creation_with_progress_tracking(self, translation_cache, mock_checkpoint_manager, test_settings):
        """Test checkpoint creation integrated with progress tracking."""
        translation_cache.set_total_chunks(100)
        
        # Simulate translation progress
        for i in range(test_settings.checkpoint_interval + 5):  # Go beyond checkpoint interval
            translation_cache.add_translation(f"chunk_{i}", {"translation": f"Translation {i}"})
            
            if translation_cache.should_create_checkpoint():
                checkpoint_id = translation_cache.create_checkpoint("/test/input.docx", "hash123")
                assert checkpoint_id is not None
        
        # Verify checkpoint was created
        mock_checkpoint_manager.save_checkpoint.assert_called()
        
        # Verify progress tracking
        progress_info = translation_cache.get_progress_info()
        assert progress_info["completed_chunks"] == test_settings.checkpoint_interval + 5


class TestTranslationCacheEdgeCases:
    """Test edge cases and error conditions for TranslationCache."""

    def test_empty_translation_result(self, translation_cache):
        """Test handling empty translation result."""
        translation_cache.add_translation("chunk_1", {})
        
        cached = translation_cache.get_translation("chunk_1")
        assert cached["translation"] == ""
        assert cached["metadata"]["tokens_used"] == 0

    def test_malformed_translation_result(self, translation_cache):
        """Test handling malformed translation result."""
        translation_cache.add_translation("chunk_1", {"invalid": "data"})
        
        cached = translation_cache.get_translation("chunk_1")
        assert cached["translation"] == ""
        assert "metadata" in cached

    def test_checkpoint_creation_without_file_info(self, translation_cache):
        """Test checkpoint creation with missing file information."""
        translation_cache.add_translation("chunk_1", {"translation": "Test"})
        
        # Test with empty file path
        checkpoint_id = translation_cache.create_checkpoint("", "hash123")
        assert checkpoint_id is not None  # Should still work
        
        # Test with empty hash
        checkpoint_id = translation_cache.create_checkpoint("/test/input.docx", "")
        assert checkpoint_id is not None  # Should still work

    def test_load_from_invalid_checkpoint(self, translation_cache):
        """Test loading from invalid checkpoint data."""
        invalid_checkpoint = CheckpointData()  # Default/empty checkpoint
        
        # Should handle empty checkpoint gracefully
        translation_cache.load_from_checkpoint(invalid_checkpoint)
        
        assert translation_cache.get_completed_count() == 0
        assert len(translation_cache) == 0

    def test_concurrent_checkpoint_creation(self, translation_cache, mock_checkpoint_manager, test_settings):
        """Test concurrent checkpoint creation attempts."""
        translation_cache.set_total_chunks(100)
        
        # Add enough translations to trigger checkpoint
        for i in range(test_settings.checkpoint_interval):
            translation_cache.add_translation(f"chunk_{i}", {"translation": f"Translation {i}"})
        
        results = []
        
        def create_checkpoint():
            if translation_cache.should_create_checkpoint():
                checkpoint_id = translation_cache.create_checkpoint("/test/input.docx", "hash123")
                results.append(checkpoint_id)
        
        # Create multiple threads trying to create checkpoints
        threads = []
        for _ in range(3):
            thread = threading.Thread(target=create_checkpoint)
            threads.append(thread)
            thread.start()
        
        for thread in threads:
            thread.join()
        
        # Only one checkpoint should be created successfully
        successful_checkpoints = [r for r in results if r is not None]
        assert len(successful_checkpoints) <= 1  # At most one should succeed due to threading