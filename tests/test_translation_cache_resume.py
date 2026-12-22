"""Tests for enhanced TranslationCache resume functionality."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData
from src.pipeline.checkpoint_manager import CheckpointManager
from src.translation.translation_cache import TranslationCache


class TestTranslationCacheResume(unittest.TestCase):
    """Test cases for TranslationCache resume functionality."""
    
    def setUp(self):
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.settings = TranslationSettings(
            enable_checkpoints=True,
            checkpoint_directory=".checkpoints",
            checkpoint_interval=5
        )
        
        # Create checkpoint manager and translation cache
        self.checkpoint_manager = CheckpointManager(self.settings, Path(self.temp_dir))
        self.cache = TranslationCache(self.checkpoint_manager, self.settings)
        
        # Sample checkpoint data with translations
        self.checkpoint_data = CheckpointData(
            checkpoint_id="test-resume-checkpoint",
            timestamp=datetime.now(),
            input_file_path="test_document.docx",
            input_file_hash="test-hash-123",
            total_chunks=10,
            completed_chunks=5,
            translations={
                "chunk_1": {
                    "chunk_id": "chunk_1",
                    "translation": "Translation 1",
                    "metadata": {"timestamp": "2025-01-26T12:00:00", "tokens_used": 50}
                },
                "chunk_2": {
                    "chunk_id": "chunk_2",
                    "translation": "Translation 2", 
                    "metadata": {"timestamp": "2025-01-26T12:01:00", "tokens_used": 45}
                },
                "chunk_3": {
                    "chunk_id": "chunk_3",
                    "translation": "Translation 3",
                    "metadata": {"timestamp": "2025-01-26T12:02:00", "tokens_used": 60}
                },
                "chunk_4": {
                    "chunk_id": "chunk_4", 
                    "translation": "Translation 4",
                    "metadata": {"timestamp": "2025-01-26T12:03:00", "tokens_used": 55}
                },
                "chunk_5": {
                    "chunk_id": "chunk_5",
                    "translation": "Translation 5",
                    "metadata": {"timestamp": "2025-01-26T12:04:00", "tokens_used": 40}
                }
            }
        )
    
    def tearDown(self):
        """Clean up test environment."""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)
    
    def test_restore_from_checkpoint(self):
        """Test restoring cache from checkpoint data."""
        # Restore from checkpoint
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        
        # Verify restoration
        self.assertEqual(self.cache.get_completed_count(), 5)
        self.assertEqual(self.cache._total_chunks, 10)
        self.assertEqual(len(self.cache._translations), 5)
        
        # Verify individual translations
        for chunk_id in ["chunk_1", "chunk_2", "chunk_3", "chunk_4", "chunk_5"]:
            self.assertTrue(self.cache.has_translation(chunk_id))
            translation = self.cache.get_translation(chunk_id)
            self.assertIsNotNone(translation)
            self.assertIn("translation", translation)
    
    def test_get_completed_chunk_ids(self):
        """Test getting set of completed chunk IDs."""
        # Initially empty
        completed_ids = self.cache.get_completed_chunk_ids()
        self.assertEqual(len(completed_ids), 0)
        
        # After restoration
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        completed_ids = self.cache.get_completed_chunk_ids()
        
        expected_ids = {"chunk_1", "chunk_2", "chunk_3", "chunk_4", "chunk_5"}
        self.assertEqual(completed_ids, expected_ids)
    
    def test_is_chunk_completed(self):
        """Test checking if specific chunk is completed."""
        # Initially not completed
        self.assertFalse(self.cache.is_chunk_completed("chunk_1"))
        
        # After restoration
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        
        # Check completed chunks
        for chunk_id in ["chunk_1", "chunk_2", "chunk_3", "chunk_4", "chunk_5"]:
            self.assertTrue(self.cache.is_chunk_completed(chunk_id))
        
        # Check non-completed chunk
        self.assertFalse(self.cache.is_chunk_completed("chunk_6"))
    
    def test_get_completed_translations(self):
        """Test getting all completed translations."""
        # Initially empty
        completed = self.cache.get_completed_translations()
        self.assertEqual(len(completed), 0)
        
        # After restoration
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        completed = self.cache.get_completed_translations()
        
        self.assertEqual(len(completed), 5)
        for chunk_id in ["chunk_1", "chunk_2", "chunk_3", "chunk_4", "chunk_5"]:
            self.assertIn(chunk_id, completed)
            self.assertIn("translation", completed[chunk_id])
    
    def test_mark_chunk_completed(self):
        """Test marking chunk as completed (alias for add_translation)."""
        translation_result = {
            "translation": "New translation",
            "tokens_used": 75,
            "retry_count": 1
        }
        
        # Initially not completed
        self.assertFalse(self.cache.is_chunk_completed("new_chunk"))
        
        # Mark as completed
        self.cache.mark_chunk_completed("new_chunk", translation_result)
        
        # Verify completion
        self.assertTrue(self.cache.is_chunk_completed("new_chunk"))
        cached_translation = self.cache.get_translation("new_chunk")
        self.assertEqual(cached_translation["translation"], "New translation")
    
    def test_get_resume_statistics(self):
        """Test getting resume statistics."""
        # Initial statistics
        stats = self.cache.get_resume_statistics()
        self.assertEqual(stats["completed_chunks"], 0)
        self.assertEqual(stats["total_chunks"], 0)
        self.assertEqual(stats["cached_translations"], 0)
        self.assertEqual(stats["progress_percentage"], 0.0)
        self.assertEqual(stats["remaining_chunks"], 0)
        
        # After restoration
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        stats = self.cache.get_resume_statistics()
        
        self.assertEqual(stats["completed_chunks"], 5)
        self.assertEqual(stats["total_chunks"], 10)
        self.assertEqual(stats["cached_translations"], 5)
        self.assertEqual(stats["progress_percentage"], 50.0)
        self.assertEqual(stats["remaining_chunks"], 5)
    
    def test_resume_with_additional_translations(self):
        """Test resuming and adding new translations."""
        # Restore from checkpoint
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        
        # Add new translation
        new_translation = {
            "translation": "New translation 6",
            "tokens_used": 65,
            "retry_count": 0
        }
        
        self.cache.add_translation("chunk_6", new_translation)
        
        # Verify updated state
        self.assertEqual(self.cache.get_completed_count(), 6)
        self.assertTrue(self.cache.is_chunk_completed("chunk_6"))
        
        # Check statistics
        stats = self.cache.get_resume_statistics()
        self.assertEqual(stats["completed_chunks"], 6)
        self.assertEqual(stats["cached_translations"], 6)
        self.assertEqual(stats["progress_percentage"], 60.0)
        self.assertEqual(stats["remaining_chunks"], 4)
    
    def test_checkpoint_creation_after_resume(self):
        """Test checkpoint creation after resuming."""
        # Set total chunks first
        self.cache.set_total_chunks(10)
        
        # Restore from checkpoint
        self.cache.restore_from_checkpoint(self.checkpoint_data)
        
        # Add enough translations to trigger checkpoint creation
        for i in range(6, 11):  # Add chunks 6-10
            translation = {
                "translation": f"Translation {i}",
                "tokens_used": 50,
                "retry_count": 0
            }
            self.cache.add_translation(f"chunk_{i}", translation)
        
        # Should trigger checkpoint creation due to interval
        self.assertTrue(self.cache.should_create_checkpoint())
        
        # Create checkpoint
        checkpoint_id = self.cache.create_checkpoint(
            "test_document.docx",
            "test-hash-456"
        )
        
        self.assertIsNotNone(checkpoint_id)
    
    def test_mixed_resume_scenario(self):
        """Test realistic mixed resume scenario."""
        # Start with partial checkpoint (5 out of 15 chunks)
        partial_checkpoint = CheckpointData(
            checkpoint_id="partial-checkpoint",
            timestamp=datetime.now(),
            input_file_path="large_document.docx",
            input_file_hash="large-hash-789",
            total_chunks=15,
            completed_chunks=5,
            translations={
                f"chunk_{i}": {
                    "translation": f"Translation {i}",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 6)
            }
        )
        
        # Restore from checkpoint
        self.cache.restore_from_checkpoint(partial_checkpoint)
        
        # Verify initial state
        stats = self.cache.get_resume_statistics()
        self.assertEqual(stats["completed_chunks"], 5)
        self.assertEqual(stats["total_chunks"], 15)
        self.assertEqual(stats["progress_percentage"], 33.33333333333333)
        self.assertEqual(stats["remaining_chunks"], 10)
        
        # Continue translation by adding remaining chunks
        for i in range(6, 16):  # Add chunks 6-15
            translation = {
                "translation": f"Translation {i}",
                "tokens_used": 55,
                "retry_count": 0
            }
            self.cache.add_translation(f"chunk_{i}", translation)
        
        # Verify final state
        final_stats = self.cache.get_resume_statistics()
        self.assertEqual(final_stats["completed_chunks"], 15)
        self.assertEqual(final_stats["progress_percentage"], 100.0)
        self.assertEqual(final_stats["remaining_chunks"], 0)
        
        # Verify all chunks are completed
        for i in range(1, 16):
            self.assertTrue(self.cache.is_chunk_completed(f"chunk_{i}"))
    
    def test_resume_with_corrupted_translations(self):
        """Test resume handling with corrupted translation data."""
        # Create checkpoint with some corrupted translation entries
        corrupted_checkpoint = CheckpointData(
            checkpoint_id="corrupted-checkpoint",
            timestamp=datetime.now(),
            input_file_path="test_document.docx",
            input_file_hash="test-hash-corrupted",
            total_chunks=5,
            completed_chunks=3,
            translations={
                "chunk_1": {
                    "translation": "Good translation",
                    "metadata": {"tokens_used": 50}
                },
                "chunk_2": {
                    # Missing translation field
                    "metadata": {"tokens_used": 45}
                },
                "chunk_3": {
                    "translation": "",  # Empty translation
                    "metadata": {"tokens_used": 40}
                }
            }
        )
        
        # Restore should still work
        self.cache.restore_from_checkpoint(corrupted_checkpoint)
        
        # Verify state
        self.assertEqual(self.cache.get_completed_count(), 3)
        self.assertTrue(self.cache.is_chunk_completed("chunk_1"))
        self.assertTrue(self.cache.is_chunk_completed("chunk_2"))
        self.assertTrue(self.cache.is_chunk_completed("chunk_3"))
        
        # Good translation should be accessible
        good_translation = self.cache.get_translation("chunk_1")
        self.assertEqual(good_translation["translation"], "Good translation")
        
        # Corrupted entries should still be accessible but may have missing data
        corrupted_translation = self.cache.get_translation("chunk_2")
        self.assertIsNotNone(corrupted_translation)


if __name__ == '__main__':
    unittest.main()