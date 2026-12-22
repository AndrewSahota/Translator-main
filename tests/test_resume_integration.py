"""Integration tests for checkpoint resume functionality."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData
from src.pipeline.checkpoint_manager import CheckpointManager
from src.pipeline.checkpoint_detector import CheckpointDetector
from src.translation.translation_cache import TranslationCache


class TestResumeIntegration(unittest.TestCase):
    """Integration tests for resume functionality."""
    
    def setUp(self):
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.temp_path = Path(self.temp_dir)
        
        self.settings = TranslationSettings(
            enable_checkpoints=True,
            checkpoint_directory=".checkpoints",
            checkpoint_interval=3
        )
        
        # Create test input file
        self.input_file = self.temp_path / "test_document.docx"
        self.input_file.write_text("test content")
        
        # Create components
        self.checkpoint_manager = CheckpointManager(self.settings, self.temp_path)
        self.checkpoint_detector = CheckpointDetector(self.checkpoint_manager, self.settings)
    
    def tearDown(self):
        """Clean up test environment."""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)
    
    def test_complete_resume_workflow(self):
        """Test the complete resume workflow from interruption to completion."""
        print("\n=== Complete Resume Workflow Test ===")
        
        # Calculate actual file hash
        actual_file_hash = self.checkpoint_manager.calculate_file_hash(self.input_file)
        print(f"Actual file hash: {actual_file_hash[:16]}...")
        
        # Phase 1: Simulate partial translation with interruption
        print("\n--- Phase 1: Simulating Translation Interruption ---")
        
        # Create translation cache and simulate partial progress
        cache1 = TranslationCache(self.checkpoint_manager, self.settings)
        cache1.set_total_chunks(10)
        
        # Simulate translating first 6 chunks before interruption
        for i in range(1, 7):
            chunk_id = f"chunk_{i}"
            translation_data = {
                "translation": f"Translated text for chunk {i}",
                "tokens_used": 50,
                "retry_count": 0
            }
            cache1.add_translation(chunk_id, translation_data)
        
        # Create checkpoint after "interruption" using actual file hash
        checkpoint_id = cache1.create_checkpoint(
            str(self.input_file),
            actual_file_hash
        )
        
        print(f"Created checkpoint: {checkpoint_id}")
        print(f"Progress before interruption: {cache1.get_completed_count()}/10 chunks")
        
        # Verify Phase 1 state
        self.assertEqual(cache1.get_completed_count(), 6)
        self.assertIsNotNone(checkpoint_id)
        
        # Phase 2: Resume detection and restoration
        print("\n--- Phase 2: Resume Detection ---")
        
        # Check for resume opportunity using actual file hash
        should_resume, resume_checkpoint = self.checkpoint_detector.should_resume(
            str(self.input_file), actual_file_hash
        )
        
        print(f"Should resume: {should_resume}")
        if resume_checkpoint:
            print(f"Resume checkpoint ID: {resume_checkpoint.checkpoint_id}")
            print(f"Resume progress: {resume_checkpoint.completed_chunks}/{resume_checkpoint.total_chunks}")
        
        # Verify resume detection
        self.assertTrue(should_resume)
        self.assertIsNotNone(resume_checkpoint)
        self.assertEqual(resume_checkpoint.completed_chunks, 6)
        self.assertEqual(resume_checkpoint.total_chunks, 10)
        
        # Phase 3: Cache restoration and completion
        print("\n--- Phase 3: Cache Restoration and Completion ---")
        
        # Create new cache and restore from checkpoint
        cache2 = TranslationCache(self.checkpoint_manager, self.settings)
        cache2.restore_from_checkpoint(resume_checkpoint)
        
        # Verify restoration
        resume_stats = cache2.get_resume_statistics()
        print(f"Restored cache stats: {resume_stats}")
        
        self.assertEqual(resume_stats["completed_chunks"], 6)
        self.assertEqual(resume_stats["total_chunks"], 10)
        self.assertEqual(resume_stats["progress_percentage"], 60.0)
        self.assertEqual(resume_stats["remaining_chunks"], 4)
        
        # Simulate completing remaining chunks (7-10)
        for i in range(7, 11):
            chunk_id = f"chunk_{i}"
            translation_data = {
                "translation": f"New translated text for chunk {i}",
                "tokens_used": 55,
                "retry_count": 0
            }
            cache2.add_translation(chunk_id, translation_data)
        
        # Verify final completion
        final_stats = cache2.get_resume_statistics()
        print(f"Final stats: {final_stats}")
        
        self.assertEqual(final_stats["completed_chunks"], 10)
        self.assertEqual(final_stats["progress_percentage"], 100.0)
        self.assertEqual(final_stats["remaining_chunks"], 0)
        
        # Verify we can access all translations (both resumed and new)
        for i in range(1, 11):
            chunk_id = f"chunk_{i}"
            self.assertTrue(cache2.is_chunk_completed(chunk_id))
            translation = cache2.get_translation(chunk_id)
            self.assertIsNotNone(translation)
            self.assertIn("translation", translation)
        
        print("[OK] Complete resume workflow test successful!")
        print(f"   - Total chunks: 10")
        print(f"   - Resumed from checkpoint: 6 chunks")
        print(f"   - Newly translated: 4 chunks")
        print(f"   - Final completion: 100%")
    
    def test_skip_completed_chunks_logic(self):
        """Test the logic for skipping already completed chunks."""
        print("\n=== Skip Completed Chunks Logic Test ===")
        
        # Create checkpoint with partial progress
        checkpoint_data = CheckpointData(
            checkpoint_id="skip-test-checkpoint",
            timestamp=datetime.now(),
            input_file_path=str(self.input_file),
            input_file_hash="skip-test-hash",
            total_chunks=8,
            completed_chunks=5,
            translations={
                f"chunk_{i}": {
                    "translation": f"Completed translation {i}",
                    "metadata": {"tokens_used": 50}
                }
                for i in range(1, 6)  # chunks 1-5 are completed
            }
        )
        
        # Save and restore checkpoint
        self.checkpoint_manager.save_checkpoint(checkpoint_data)
        cache = TranslationCache(self.checkpoint_manager, self.settings)
        cache.restore_from_checkpoint(checkpoint_data)
        
        # Define all chunks that need processing
        all_chunk_ids = [f"chunk_{i}" for i in range(1, 9)]  # chunks 1-8
        
        # Test skip logic
        completed_chunks = []
        new_chunks_to_translate = []
        
        for chunk_id in all_chunk_ids:
            if cache.is_chunk_completed(chunk_id):
                completed_chunks.append(chunk_id)
            else:
                new_chunks_to_translate.append(chunk_id)
        
        print(f"Completed chunks (to skip): {completed_chunks}")
        print(f"New chunks to translate: {new_chunks_to_translate}")
        
        # Verify skip logic
        expected_completed = ["chunk_1", "chunk_2", "chunk_3", "chunk_4", "chunk_5"]
        expected_new = ["chunk_6", "chunk_7", "chunk_8"]
        
        self.assertEqual(completed_chunks, expected_completed)
        self.assertEqual(new_chunks_to_translate, expected_new)
        
        # Verify we can access completed translations
        for chunk_id in completed_chunks:
            translation = cache.get_translation(chunk_id)
            self.assertIsNotNone(translation)
            self.assertIn("translation", translation)
        
        print("[OK] Skip logic test successful!")
        print(f"   - Chunks to skip: {len(completed_chunks)}")
        print(f"   - Chunks to translate: {len(new_chunks_to_translate)}")
    
    def test_multiple_checkpoints_selection(self):
        """Test selection of best checkpoint when multiple exist."""
        print("\n=== Multiple Checkpoints Selection Test ===")
        
        # Create multiple checkpoints at different stages
        checkpoints = []
        
        # Checkpoint 1: Early progress (3 chunks)
        checkpoint1 = CheckpointData(
            checkpoint_id="early-checkpoint",
            timestamp=datetime.now(),
            input_file_path=str(self.input_file),
            input_file_hash="multi-test-hash",
            total_chunks=10,
            completed_chunks=3,
            translations={f"chunk_{i}": {"translation": f"Early {i}"} for i in range(1, 4)}
        )
        
        # Checkpoint 2: Later progress (7 chunks) - should be selected
        checkpoint2 = CheckpointData(
            checkpoint_id="later-checkpoint", 
            timestamp=datetime.now(),
            input_file_path=str(self.input_file),
            input_file_hash="multi-test-hash",
            total_chunks=10,
            completed_chunks=7,
            translations={f"chunk_{i}": {"translation": f"Later {i}"} for i in range(1, 8)}
        )
        
        # Save both checkpoints
        self.checkpoint_manager.save_checkpoint(checkpoint1)
        self.checkpoint_manager.save_checkpoint(checkpoint2)
        
        # Test checkpoint selection
        best_checkpoint = self.checkpoint_detector.get_best_checkpoint(
            str(self.input_file), "multi-test-hash"
        )
        
        print(f"Selected checkpoint: {best_checkpoint.checkpoint_id}")
        print(f"Selected progress: {best_checkpoint.completed_chunks}/{best_checkpoint.total_chunks}")
        
        # Verify best checkpoint selection (should select the one with most progress)
        self.assertIsNotNone(best_checkpoint)
        self.assertEqual(best_checkpoint.checkpoint_id, "later-checkpoint")
        self.assertEqual(best_checkpoint.completed_chunks, 7)
        
        print("✅ Multiple checkpoints selection test successful!")
        print(f"   - Selected most advanced checkpoint: {best_checkpoint.completed_chunks}/10 chunks")
    
    def test_large_scale_scenario(self):
        """Test scenario similar to user's original problem (4243/7628 chunks)."""
        print("\n=== Large Scale Resume Scenario Test ===")
        
        # Simulate user's scenario: lost progress at chunk 4243/7628
        large_checkpoint = CheckpointData(
            checkpoint_id="large-scale-test",
            timestamp=datetime.now(),
            input_file_path=str(self.input_file),
            input_file_hash="large-scale-hash",
            total_chunks=7628,
            completed_chunks=4243,
            translations={
                # Just simulate a few translations for memory efficiency
                f"chunk_{i}": {"translation": f"Large scale translation {i}"}
                for i in range(1, 21)  # Just first 20 for testing
            }
        )
        
        # Save checkpoint and test resume
        self.checkpoint_manager.save_checkpoint(large_checkpoint)
        
        should_resume, resume_checkpoint = self.checkpoint_detector.should_resume(
            str(self.input_file), "large-scale-hash"
        )
        
        self.assertTrue(should_resume)
        self.assertEqual(resume_checkpoint.completed_chunks, 4243)
        self.assertEqual(resume_checkpoint.total_chunks, 7628)
        
        # Calculate savings
        progress_percentage = resume_checkpoint.get_progress_percentage()
        remaining_chunks = resume_checkpoint.get_remaining_chunks()
        
        # Estimate time saved (assuming 3 seconds per chunk)
        estimated_seconds_saved = resume_checkpoint.completed_chunks * 3
        hours_saved = estimated_seconds_saved // 3600
        minutes_saved = (estimated_seconds_saved % 3600) // 60
        
        print(f"Large scale scenario results:")
        print(f"   - Progress: {resume_checkpoint.completed_chunks:,}/{resume_checkpoint.total_chunks:,} chunks")
        print(f"   - Completion: {progress_percentage:.1f}%")
        print(f"   - Remaining: {remaining_chunks:,} chunks")
        print(f"   - Estimated time saved: {hours_saved}h {minutes_saved}m")
        
        # Verify this represents significant progress
        self.assertGreater(progress_percentage, 50.0)
        self.assertLess(remaining_chunks, resume_checkpoint.total_chunks)
        self.assertGreater(hours_saved, 2)  # Should save multiple hours
        
        print("✅ Large scale scenario test successful!")
        print("   - Demonstrates value of checkpoint system for large documents")


if __name__ == '__main__':
    unittest.main()