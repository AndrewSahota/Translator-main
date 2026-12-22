"""Tests for checkpoint detection and resume logic."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData, CheckpointInfo
from src.pipeline.checkpoint_detector import CheckpointDetector
from src.pipeline.checkpoint_manager import CheckpointManager


class TestCheckpointDetector(unittest.TestCase):
    """Test cases for CheckpointDetector functionality."""
    
    def setUp(self):
        """Set up test environment."""
        self.temp_dir = tempfile.mkdtemp()
        self.settings = TranslationSettings(
            enable_checkpoints=True,
            checkpoint_directory=".checkpoints"
        )
        
        # Create test input file
        self.input_file = Path(self.temp_dir) / "test_document.docx"
        self.input_file.write_text("test content")
        
        # Create checkpoint manager and detector
        self.checkpoint_manager = CheckpointManager(self.settings, Path(self.temp_dir))
        self.detector = CheckpointDetector(self.checkpoint_manager, self.settings)
        
        # Sample checkpoint data
        self.sample_checkpoint = CheckpointData(
            checkpoint_id="test-checkpoint-1",
            timestamp=datetime.now() - timedelta(hours=1),
            input_file_path=str(self.input_file),
            input_file_hash="test-hash-123",
            total_chunks=100,
            completed_chunks=50,
            translations={"chunk_1": {"translation": "test translation"}}
        )
    
    def tearDown(self):
        """Clean up test environment."""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)
    
    def test_find_checkpoints_empty(self):
        """Test finding checkpoints when none exist."""
        checkpoints = self.detector.find_checkpoints(str(self.input_file))
        self.assertEqual(len(checkpoints), 0)
    
    def test_find_checkpoints_with_existing(self):
        """Test finding existing checkpoints."""
        # Create a checkpoint file
        checkpoint_path = self.checkpoint_manager.save_checkpoint(self.sample_checkpoint)
        self.assertTrue(checkpoint_path.exists())
        
        # Find checkpoints
        checkpoints = self.detector.find_checkpoints(str(self.input_file))
        
        self.assertEqual(len(checkpoints), 1)
        checkpoint_info = checkpoints[0]
        self.assertIsInstance(checkpoint_info, CheckpointInfo)
        self.assertEqual(checkpoint_info.checkpoint_id, "test-checkpoint-1")
        self.assertEqual(checkpoint_info.completed_chunks, 50)
        self.assertEqual(checkpoint_info.total_chunks, 100)
        self.assertEqual(checkpoint_info.progress_percentage, 50.0)
    
    def test_validate_checkpoint_compatibility_valid(self):
        """Test checkpoint compatibility validation for valid checkpoint."""
        current_hash = "test-hash-123"
        
        # Mock the checkpoint manager methods
        with patch.object(self.checkpoint_manager, 'calculate_file_hash', return_value=current_hash):
            with patch.object(self.checkpoint_manager, 'verify_checkpoint_integrity', return_value=True):
                is_compatible = self.detector.validate_checkpoint_compatibility(
                    self.sample_checkpoint, current_hash
                )
                
        self.assertTrue(is_compatible)
    
    def test_validate_checkpoint_compatibility_hash_mismatch(self):
        """Test checkpoint compatibility with hash mismatch."""
        current_hash = "different-hash-456"
        
        with patch.object(self.checkpoint_manager, 'verify_checkpoint_integrity', return_value=True):
            is_compatible = self.detector.validate_checkpoint_compatibility(
                self.sample_checkpoint, current_hash
            )
            
        # Should still be compatible, but hash mismatch noted
        self.assertTrue(is_compatible)
    
    def test_validate_checkpoint_compatibility_integrity_fail(self):
        """Test checkpoint compatibility with integrity failure."""
        current_hash = "test-hash-123"
        
        with patch.object(self.checkpoint_manager, 'verify_checkpoint_integrity', return_value=False):
            is_compatible = self.detector.validate_checkpoint_compatibility(
                self.sample_checkpoint, current_hash
            )
            
        self.assertFalse(is_compatible)
    
    def test_validate_checkpoint_compatibility_no_progress(self):
        """Test checkpoint compatibility with no completed chunks."""
        checkpoint_no_progress = CheckpointData(
            checkpoint_id="test-checkpoint-empty",
            input_file_path=str(self.input_file),
            input_file_hash="test-hash-123",
            total_chunks=100,
            completed_chunks=0,
            translations={}
        )
        
        with patch.object(self.checkpoint_manager, 'verify_checkpoint_integrity', return_value=True):
            is_compatible = self.detector.validate_checkpoint_compatibility(
                checkpoint_no_progress, "test-hash-123"
            )
            
        self.assertFalse(is_compatible)
    
    def test_validate_checkpoint_compatibility_complete(self):
        """Test checkpoint compatibility with completed translation."""
        checkpoint_complete = CheckpointData(
            checkpoint_id="test-checkpoint-complete",
            input_file_path=str(self.input_file),
            input_file_hash="test-hash-123",
            total_chunks=100,
            completed_chunks=100,
            translations={}
        )
        
        with patch.object(self.checkpoint_manager, 'verify_checkpoint_integrity', return_value=True):
            is_compatible = self.detector.validate_checkpoint_compatibility(
                checkpoint_complete, "test-hash-123"
            )
            
        self.assertFalse(is_compatible)
    
    def test_get_best_checkpoint_none_available(self):
        """Test getting best checkpoint when none are available."""
        best_checkpoint = self.detector.get_best_checkpoint(
            str(self.input_file), "test-hash-123"
        )
        self.assertIsNone(best_checkpoint)
    
    def test_get_best_checkpoint_with_valid(self):
        """Test getting best checkpoint with valid options."""
        # Create checkpoint file
        self.checkpoint_manager.save_checkpoint(self.sample_checkpoint)
        
        with patch.object(self.checkpoint_manager, 'calculate_file_hash', return_value="test-hash-123"):
            best_checkpoint = self.detector.get_best_checkpoint(
                str(self.input_file), "test-hash-123"
            )
            
        self.assertIsNotNone(best_checkpoint)
        self.assertEqual(best_checkpoint.checkpoint_id, "test-checkpoint-1")
    
    def test_should_resume_disabled_checkpoints(self):
        """Test should_resume when checkpoints are disabled."""
        disabled_settings = TranslationSettings(enable_checkpoints=False)
        detector = CheckpointDetector(self.checkpoint_manager, disabled_settings)
        
        should_resume, checkpoint = detector.should_resume(str(self.input_file), "test-hash")
        
        self.assertFalse(should_resume)
        self.assertIsNone(checkpoint)
    
    def test_should_resume_no_checkpoints(self):
        """Test should_resume when no checkpoints exist."""
        should_resume, checkpoint = self.detector.should_resume(
            str(self.input_file), "test-hash-123"
        )
        
        self.assertFalse(should_resume)
        self.assertIsNone(checkpoint)
    
    def test_should_resume_with_compatible_checkpoint(self):
        """Test should_resume with a compatible checkpoint."""
        # Create checkpoint file
        self.checkpoint_manager.save_checkpoint(self.sample_checkpoint)
        
        with patch.object(self.checkpoint_manager, 'calculate_file_hash', return_value="test-hash-123"):
            should_resume, checkpoint = self.detector.should_resume(
                str(self.input_file), "test-hash-123"
            )
            
        self.assertTrue(should_resume)
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint.checkpoint_id, "test-checkpoint-1")
    
    def test_prompt_user_for_checkpoint_selection_no_checkpoints(self):
        """Test user prompt when no checkpoints are available."""
        result = self.detector.prompt_user_for_checkpoint_selection([])
        self.assertIsNone(result)
    
    def test_prompt_user_for_checkpoint_selection_with_recommended(self):
        """Test user prompt with recommended checkpoints."""
        checkpoint_info = CheckpointInfo(
            checkpoint_file=Path("test.json"),
            checkpoint_id="test-checkpoint-1",
            timestamp=datetime.now(),
            progress_percentage=50.0,
            completed_chunks=50,
            total_chunks=100,
            is_compatible=True,
            file_hash_match=True
        )
        
        # Mock the checkpoint loading
        with patch.object(self.checkpoint_manager, 'load_checkpoint', return_value=self.sample_checkpoint):
            result = self.detector.prompt_user_for_checkpoint_selection([checkpoint_info])
            
        self.assertIsNotNone(result)
        self.assertEqual(result.checkpoint_id, "test-checkpoint-1")
    
    def test_estimate_time_saved(self):
        """Test time estimation functionality."""
        time_str = self.detector._estimate_time_saved(self.sample_checkpoint)
        self.assertIsNotNone(time_str)
        # 50 chunks * 3 seconds = 150 seconds = 2m 30s
        self.assertIn("m", time_str)


class TestCheckpointInfo(unittest.TestCase):
    """Test cases for CheckpointInfo data class."""
    
    def setUp(self):
        """Set up test data."""
        self.checkpoint_info = CheckpointInfo(
            checkpoint_file=Path("test.json"),
            checkpoint_id="test-123",
            timestamp=datetime(2025, 1, 26, 12, 0, 0),
            progress_percentage=55.7,
            completed_chunks=4250,
            total_chunks=7628,
            is_compatible=True,
            file_hash_match=True
        )
    
    def test_get_remaining_chunks(self):
        """Test remaining chunks calculation."""
        remaining = self.checkpoint_info.get_remaining_chunks()
        self.assertEqual(remaining, 3378)  # 7628 - 4250
    
    def test_format_progress_display(self):
        """Test progress display formatting."""
        display = self.checkpoint_info.format_progress_display()
        self.assertEqual(display, "4,250/7,628 chunks (55.7%)")
    
    def test_format_timestamp_display(self):
        """Test timestamp display formatting."""
        display = self.checkpoint_info.format_timestamp_display()
        self.assertEqual(display, "2025-01-26 12:00:00")
    
    def test_get_status_indicators_compatible(self):
        """Test status indicators for compatible checkpoint."""
        indicators = self.checkpoint_info.get_status_indicators()
        self.assertIn("✅", indicators)  # Compatible and hash matches
        self.assertIn("🔄", indicators)  # In progress (>50%)
    
    def test_get_status_indicators_hash_mismatch(self):
        """Test status indicators for hash mismatch."""
        self.checkpoint_info.file_hash_match = False
        indicators = self.checkpoint_info.get_status_indicators()
        self.assertIn("⚠️", indicators)  # Compatible but hash mismatch
    
    def test_get_status_indicators_not_compatible(self):
        """Test status indicators for incompatible checkpoint."""
        self.checkpoint_info.is_compatible = False
        indicators = self.checkpoint_info.get_status_indicators()
        self.assertIn("❌", indicators)  # Not compatible
    
    def test_estimate_time_saved_minutes(self):
        """Test time estimation in minutes."""
        minutes = self.checkpoint_info.estimate_time_saved_minutes()
        # 4250 chunks * 3 seconds = 12750 seconds = 212.5 minutes = 212
        self.assertEqual(minutes, 212)
    
    def test_estimate_time_saved_not_compatible(self):
        """Test time estimation for incompatible checkpoint."""
        self.checkpoint_info.is_compatible = False
        minutes = self.checkpoint_info.estimate_time_saved_minutes()
        self.assertIsNone(minutes)
    
    def test_should_recommend_resume_true(self):
        """Test resume recommendation for good checkpoint."""
        should_recommend = self.checkpoint_info.should_recommend_resume()
        self.assertTrue(should_recommend)
    
    def test_should_recommend_resume_complete(self):
        """Test resume recommendation for complete checkpoint."""
        self.checkpoint_info.progress_percentage = 100.0
        should_recommend = self.checkpoint_info.should_recommend_resume()
        self.assertFalse(should_recommend)
    
    def test_should_recommend_resume_no_progress(self):
        """Test resume recommendation for checkpoint with no progress."""
        self.checkpoint_info.completed_chunks = 0
        should_recommend = self.checkpoint_info.should_recommend_resume()
        self.assertFalse(should_recommend)
    
    def test_should_recommend_resume_hash_mismatch(self):
        """Test resume recommendation with hash mismatch."""
        self.checkpoint_info.file_hash_match = False
        should_recommend = self.checkpoint_info.should_recommend_resume()
        self.assertFalse(should_recommend)


if __name__ == '__main__':
    unittest.main()