"""Unit tests for checkpoint manager."""

import json
import pytest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch, mock_open

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData
from src.pipeline.checkpoint_manager import CheckpointManager


class TestCheckpointManager:
    """Test cases for CheckpointManager class."""
    
    def test_initialization_with_checkpoints_enabled(self):
        """Test CheckpointManager initialization with checkpoints enabled."""
        settings = TranslationSettings(enable_checkpoints=True)
        
        with patch.object(CheckpointManager, 'create_checkpoint_directory') as mock_create:
            manager = CheckpointManager(settings)
            
            assert manager.settings == settings
            assert manager.checkpoint_directory.name == ".checkpoints"
            mock_create.assert_called_once()
    
    def test_initialization_with_checkpoints_disabled(self):
        """Test CheckpointManager initialization with checkpoints disabled."""
        settings = TranslationSettings(enable_checkpoints=False)
        
        with patch.object(CheckpointManager, 'create_checkpoint_directory') as mock_create:
            manager = CheckpointManager(settings)
            
            assert manager.settings == settings
            # Should not create directory when disabled
            mock_create.assert_not_called()
    
    def test_initialization_with_custom_directory(self):
        """Test CheckpointManager initialization with custom base directory."""
        settings = TranslationSettings(enable_checkpoints=True)
        custom_base = Path("/custom/base")
        
        with patch.object(CheckpointManager, 'create_checkpoint_directory'):
            manager = CheckpointManager(settings, custom_base)
            
            assert manager.base_directory == custom_base
            assert manager.checkpoint_directory == custom_base / ".checkpoints"
    
    @patch('pathlib.Path.mkdir')
    def test_create_checkpoint_directory(self, mock_mkdir):
        """Test checkpoint directory creation."""
        settings = TranslationSettings(enable_checkpoints=False)  # Disable auto-create
        manager = CheckpointManager(settings)
        
        manager.create_checkpoint_directory()
        
        mock_mkdir.assert_called_once_with(parents=True, exist_ok=True)
    
    @patch('pathlib.Path.mkdir')
    def test_create_checkpoint_directory_error(self, mock_mkdir):
        """Test checkpoint directory creation error handling."""
        settings = TranslationSettings(enable_checkpoints=False)
        manager = CheckpointManager(settings)
        
        mock_mkdir.side_effect = OSError("Permission denied")
        
        with pytest.raises(OSError):
            manager.create_checkpoint_directory()
    
    def test_save_checkpoint_disabled(self):
        """Test save_checkpoint when checkpoints are disabled."""
        settings = TranslationSettings(enable_checkpoints=False)
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(input_file_path="/test/file.docx")
        result = manager.save_checkpoint(checkpoint)
        
        # Should return empty Path when disabled
        assert result == Path()
    
    @patch('pathlib.Path.open', new_callable=mock_open)
    @patch('pathlib.Path.replace')
    @patch.object(CheckpointManager, 'cleanup_old_checkpoints')
    def test_save_checkpoint_success(self, mock_cleanup, mock_replace, mock_file):
        """Test successful checkpoint saving."""
        settings = TranslationSettings(enable_checkpoints=True)
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5
        )
        
        result = manager.save_checkpoint(checkpoint)
        
        # Check that file was written
        mock_file.assert_called()
        mock_replace.assert_called_once()
        mock_cleanup.assert_called_once()
        
        # Check result path
        expected_filename = "file_test-123.json"
        assert result.name == expected_filename
    
    @patch('pathlib.Path.open', side_effect=OSError("Write failed"))
    def test_save_checkpoint_error(self, mock_file):
        """Test save_checkpoint error handling."""
        settings = TranslationSettings(enable_checkpoints=True)
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(input_file_path="/test/file.docx")
        
        with pytest.raises(OSError):
            manager.save_checkpoint(checkpoint)
    
    @patch('pathlib.Path.exists', return_value=True)
    @patch('pathlib.Path.open', new_callable=mock_open)
    def test_load_checkpoint_success(self, mock_file, mock_exists):
        """Test successful checkpoint loading."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        # Mock checkpoint data
        checkpoint_dict = {
            "checkpoint_id": "test-123",
            "timestamp": "2023-01-01T12:00:00",
            "input_file_path": "/test/file.docx",
            "input_file_hash": "abc123",
            "total_chunks": 10,
            "completed_chunks": 5,
            "last_chunk_index": 4,
            "translations": {},
            "glossary_path": None,
            "settings_snapshot": {},
            "checksum": "test_checksum"
        }
        
        mock_file.return_value.read.return_value = json.dumps(checkpoint_dict)
        
        with patch.object(CheckpointData, 'verify_integrity', return_value=True):
            checkpoint_path = Path("/test/checkpoint.json")
            result = manager.load_checkpoint(checkpoint_path)
            
            assert isinstance(result, CheckpointData)
            assert result.checkpoint_id == "test-123"
            assert result.total_chunks == 10
            assert result.completed_chunks == 5
    
    @patch('pathlib.Path.exists', return_value=False)
    def test_load_checkpoint_file_not_found(self, mock_exists):
        """Test load_checkpoint with non-existent file."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint_path = Path("/test/nonexistent.json")
        
        with pytest.raises(FileNotFoundError):
            manager.load_checkpoint(checkpoint_path)
    
    @patch('pathlib.Path.exists', return_value=True)
    @patch('pathlib.Path.open', new_callable=mock_open)
    def test_load_checkpoint_integrity_failure(self, mock_file, mock_exists):
        """Test load_checkpoint with integrity verification failure."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint_dict = {
            "checkpoint_id": "test-123",
            "timestamp": "2023-01-01T12:00:00",
            "input_file_path": "/test/file.docx",
            "input_file_hash": "abc123",
            "total_chunks": 10,
            "completed_chunks": 5,
            "last_chunk_index": 4,
            "translations": {},
            "glossary_path": None,
            "settings_snapshot": {},
            "checksum": "invalid_checksum"
        }
        
        mock_file.return_value.read.return_value = json.dumps(checkpoint_dict)
        
        checkpoint_path = Path("/test/checkpoint.json")
        
        with pytest.raises(ValueError, match="integrity verification failed"):
            manager.load_checkpoint(checkpoint_path)
    
    @patch.object(CheckpointManager, 'create_checkpoint_directory')
    def test_list_checkpoints(self, mock_create_dir):
        """Test listing checkpoint files."""
        settings = TranslationSettings(enable_checkpoints=False)  # Disable auto-create
        manager = CheckpointManager(settings)
        
        # Mock checkpoint files
        checkpoint1 = Mock(spec=Path)
        checkpoint1.stat.return_value = Mock(st_mtime=1000)  # older
        checkpoint2 = Mock(spec=Path)
        checkpoint2.stat.return_value = Mock(st_mtime=2000)  # newer
        
        # Mock the checkpoint directory
        mock_checkpoint_dir = Mock(spec=Path)
        mock_checkpoint_dir.exists.return_value = True
        mock_checkpoint_dir.glob.return_value = [checkpoint1, checkpoint2]
        
        manager.checkpoint_directory = mock_checkpoint_dir
        
        result = manager.list_checkpoints("/test/file.docx")
        
        # Should be sorted newest first
        assert len(result) == 2
        assert result[0] == checkpoint2  # newer file first
        assert result[1] == checkpoint1
    
    @patch('pathlib.Path.exists', return_value=False)
    def test_list_checkpoints_no_directory(self, mock_exists):
        """Test list_checkpoints when directory doesn't exist."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        result = manager.list_checkpoints("/test/file.docx")
        assert result == []
    
    @patch.object(CheckpointManager, 'list_checkpoints')
    @patch('pathlib.Path.unlink')
    def test_cleanup_old_checkpoints(self, mock_unlink, mock_list):
        """Test cleanup of old checkpoint files."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        # Mock 5 checkpoint files
        checkpoints = [Path(f"/checkpoints/file_{i}.json") for i in range(5)]
        mock_list.return_value = checkpoints
        
        # Keep only 3 files
        manager.cleanup_old_checkpoints("/test/file.docx", 3)
        
        # Should remove the 2 oldest files
        assert mock_unlink.call_count == 2
        mock_unlink.assert_any_call()
    
    @patch.object(CheckpointManager, 'list_checkpoints')
    def test_cleanup_old_checkpoints_under_limit(self, mock_list):
        """Test cleanup when file count is under limit."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        # Mock 2 checkpoint files
        checkpoints = [Path(f"/checkpoints/file_{i}.json") for i in range(2)]
        mock_list.return_value = checkpoints
        
        with patch('pathlib.Path.unlink') as mock_unlink:
            # Keep 5 files - no cleanup needed
            manager.cleanup_old_checkpoints("/test/file.docx", 5)
            mock_unlink.assert_not_called()
    
    @patch('pathlib.Path.open', new_callable=mock_open, read_data=b"test file content")
    def test_calculate_file_hash(self, mock_file):
        """Test file hash calculation."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        file_path = Path("/test/file.docx")
        result = manager.calculate_file_hash(file_path)
        
        # Should return a valid SHA-256 hash
        assert isinstance(result, str)
        assert len(result) == 64  # SHA-256 produces 64-character hex string
        mock_file.assert_called_once()
    
    @patch('pathlib.Path.open', side_effect=OSError("File read error"))
    def test_calculate_file_hash_error(self, mock_file):
        """Test file hash calculation error handling."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        file_path = Path("/test/file.docx")
        
        with pytest.raises(OSError):
            manager.calculate_file_hash(file_path)
    
    def test_verify_checkpoint_integrity_valid(self):
        """Test checkpoint integrity verification with valid data."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5,
            translations={"chunk1": {"text": "test"}}
        )
        
        result = manager.verify_checkpoint_integrity(checkpoint)
        assert result is True
    
    def test_verify_checkpoint_integrity_invalid(self):
        """Test checkpoint integrity verification with invalid data."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        # Test missing required fields
        checkpoint = CheckpointData(checkpoint_id="", input_file_path="")
        result = manager.verify_checkpoint_integrity(checkpoint)
        assert result is False
        
        # Test invalid progress values
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx",
            total_chunks=-1,
            completed_chunks=10
        )
        result = manager.verify_checkpoint_integrity(checkpoint)
        assert result is False
        
        # Test completed > total
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx",
            total_chunks=5,
            completed_chunks=10
        )
        result = manager.verify_checkpoint_integrity(checkpoint)
        assert result is False
    
    @patch.object(CheckpointManager, 'list_checkpoints')
    @patch.object(CheckpointManager, 'load_checkpoint')
    def test_find_latest_checkpoint_success(self, mock_load, mock_list):
        """Test finding the latest valid checkpoint."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint_files = [Path("/test/checkpoint1.json"), Path("/test/checkpoint2.json")]
        mock_list.return_value = checkpoint_files
        
        valid_checkpoint = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx"
        )
        mock_load.return_value = valid_checkpoint
        
        result = manager.find_latest_checkpoint("/test/file.docx")
        
        assert result == valid_checkpoint
        mock_load.assert_called_once_with(checkpoint_files[0])
    
    @patch.object(CheckpointManager, 'list_checkpoints')
    def test_find_latest_checkpoint_none_found(self, mock_list):
        """Test finding latest checkpoint when none exist."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        mock_list.return_value = []
        
        result = manager.find_latest_checkpoint("/test/file.docx")
        assert result is None
    
    @patch('pathlib.Path.exists', return_value=True)
    @patch.object(CheckpointManager, 'calculate_file_hash')
    def test_is_checkpoint_valid_for_file_success(self, mock_hash, mock_exists):
        """Test checkpoint validation for file - success case."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(
            input_file_path="/test/file.docx",
            input_file_hash="abc123"
        )
        
        mock_hash.return_value = "abc123"
        
        result = manager.is_checkpoint_valid_for_file(checkpoint, Path("/test/file.docx"))
        assert result is True
    
    @patch('pathlib.Path.exists', return_value=False)
    def test_is_checkpoint_valid_for_file_missing(self, mock_exists):
        """Test checkpoint validation when file is missing."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(input_file_path="/test/file.docx")
        
        result = manager.is_checkpoint_valid_for_file(checkpoint, Path("/test/file.docx"))
        assert result is False
    
    @patch('pathlib.Path.exists', return_value=True)
    @patch.object(CheckpointManager, 'calculate_file_hash')
    def test_is_checkpoint_valid_for_file_hash_mismatch(self, mock_hash, mock_exists):
        """Test checkpoint validation with hash mismatch."""
        settings = TranslationSettings()
        manager = CheckpointManager(settings)
        
        checkpoint = CheckpointData(
            input_file_path="/test/file.docx",
            input_file_hash="old_hash"
        )
        
        mock_hash.return_value = "new_hash"
        
        result = manager.is_checkpoint_valid_for_file(checkpoint, Path("/test/file.docx"))
        assert result is False