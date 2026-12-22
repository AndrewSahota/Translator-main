"""Unit tests for checkpoint data structures."""

import json
import pytest
from datetime import datetime
from unittest.mock import patch

from src.models.checkpoint import CheckpointData


class TestCheckpointData:
    """Test cases for CheckpointData class."""
    
    def test_checkpoint_data_initialization_default(self):
        """Test CheckpointData initialization with default values."""
        checkpoint = CheckpointData()
        
        assert checkpoint.checkpoint_id is not None
        assert isinstance(checkpoint.timestamp, datetime)
        assert checkpoint.input_file_path == ""
        assert checkpoint.input_file_hash == ""
        assert checkpoint.total_chunks == 0
        assert checkpoint.completed_chunks == 0
        assert checkpoint.last_chunk_index == -1
        assert checkpoint.translations == {}
        assert checkpoint.glossary_path is None
        assert checkpoint.settings_snapshot == {}
        assert checkpoint.checksum != ""
    
    def test_checkpoint_data_initialization_with_values(self):
        """Test CheckpointData initialization with provided values."""
        test_timestamp = datetime(2023, 1, 1, 12, 0, 0)
        test_translations = {"chunk1": {"text": "translated"}}
        test_settings = {"temperature": 0.2}
        
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            timestamp=test_timestamp,
            input_file_path="/test/file.docx",
            input_file_hash="abc123",
            total_chunks=100,
            completed_chunks=50,
            last_chunk_index=49,
            translations=test_translations,
            glossary_path="/test/glossary.json",
            settings_snapshot=test_settings
        )
        
        assert checkpoint.checkpoint_id == "test-123"
        assert checkpoint.timestamp == test_timestamp
        assert checkpoint.input_file_path == "/test/file.docx"
        assert checkpoint.input_file_hash == "abc123"
        assert checkpoint.total_chunks == 100
        assert checkpoint.completed_chunks == 50
        assert checkpoint.last_chunk_index == 49
        assert checkpoint.translations == test_translations
        assert checkpoint.glossary_path == "/test/glossary.json"
        assert checkpoint.settings_snapshot == test_settings
        assert checkpoint.checksum != ""
    
    def test_checksum_calculation(self):
        """Test checksum calculation and integrity verification."""
        checkpoint = CheckpointData(
            input_file_path="/test/file.docx",
            input_file_hash="abc123",
            total_chunks=10,
            completed_chunks=5
        )
        
        original_checksum = checkpoint.checksum
        assert original_checksum != ""
        
        # Verify integrity
        assert checkpoint.verify_integrity() is True
        
        # Modify data and verify checksum changes
        checkpoint.completed_chunks = 6
        new_checksum = checkpoint.calculate_checksum()
        assert new_checksum != original_checksum
        
        # Update checksum and verify integrity again
        checkpoint.checksum = new_checksum
        assert checkpoint.verify_integrity() is True
    
    def test_integrity_verification_failure(self):
        """Test integrity verification failure when checksum is tampered."""
        checkpoint = CheckpointData(
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5
        )
        
        # Tamper with checksum
        checkpoint.checksum = "invalid_checksum"
        assert checkpoint.verify_integrity() is False
    
    def test_to_dict_serialization(self):
        """Test conversion to dictionary for serialization."""
        test_timestamp = datetime(2023, 1, 1, 12, 0, 0)
        checkpoint = CheckpointData(
            checkpoint_id="test-123",
            timestamp=test_timestamp,
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5
        )
        
        data_dict = checkpoint.to_dict()
        
        assert data_dict["checkpoint_id"] == "test-123"
        assert data_dict["timestamp"] == "2023-01-01T12:00:00"
        assert data_dict["input_file_path"] == "/test/file.docx"
        assert data_dict["total_chunks"] == 10
        assert data_dict["completed_chunks"] == 5
        assert "checksum" in data_dict
    
    def test_from_dict_deserialization(self):
        """Test creation from dictionary representation."""
        data_dict = {
            "checkpoint_id": "test-123",
            "timestamp": "2023-01-01T12:00:00",
            "input_file_path": "/test/file.docx",
            "input_file_hash": "abc123",
            "total_chunks": 10,
            "completed_chunks": 5,
            "last_chunk_index": 4,
            "translations": {"chunk1": {"text": "test"}},
            "glossary_path": "/test/glossary.json",
            "settings_snapshot": {"temp": 0.2},
            "checksum": "test_checksum"
        }
        
        checkpoint = CheckpointData.from_dict(data_dict)
        
        assert checkpoint.checkpoint_id == "test-123"
        assert checkpoint.timestamp == datetime(2023, 1, 1, 12, 0, 0)
        assert checkpoint.input_file_path == "/test/file.docx"
        assert checkpoint.input_file_hash == "abc123"
        assert checkpoint.total_chunks == 10
        assert checkpoint.completed_chunks == 5
        assert checkpoint.last_chunk_index == 4
        assert checkpoint.translations == {"chunk1": {"text": "test"}}
        assert checkpoint.glossary_path == "/test/glossary.json"
        assert checkpoint.settings_snapshot == {"temp": 0.2}
        assert checkpoint.checksum == "test_checksum"
    
    def test_round_trip_serialization(self):
        """Test round-trip serialization (to_dict -> from_dict)."""
        original = CheckpointData(
            checkpoint_id="test-123",
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5,
            translations={"chunk1": {"text": "test"}}
        )
        
        # Serialize and deserialize
        data_dict = original.to_dict()
        restored = CheckpointData.from_dict(data_dict)
        
        assert restored.checkpoint_id == original.checkpoint_id
        assert restored.input_file_path == original.input_file_path
        assert restored.total_chunks == original.total_chunks
        assert restored.completed_chunks == original.completed_chunks
        assert restored.translations == original.translations
        assert restored.checksum == original.checksum
        assert restored.verify_integrity() is True
    
    def test_progress_percentage_calculation(self):
        """Test progress percentage calculation."""
        # Test normal case
        checkpoint = CheckpointData(total_chunks=100, completed_chunks=25)
        assert checkpoint.get_progress_percentage() == 25.0
        
        # Test zero total chunks
        checkpoint = CheckpointData(total_chunks=0, completed_chunks=0)
        assert checkpoint.get_progress_percentage() == 0.0
        
        # Test complete
        checkpoint = CheckpointData(total_chunks=50, completed_chunks=50)
        assert checkpoint.get_progress_percentage() == 100.0
    
    def test_is_complete(self):
        """Test completion status check."""
        # Test incomplete
        checkpoint = CheckpointData(total_chunks=10, completed_chunks=5)
        assert checkpoint.is_complete() is False
        
        # Test complete
        checkpoint = CheckpointData(total_chunks=10, completed_chunks=10)
        assert checkpoint.is_complete() is True
        
        # Test zero chunks (incomplete)
        checkpoint = CheckpointData(total_chunks=0, completed_chunks=0)
        assert checkpoint.is_complete() is False
        
        # Test over-completion (should still be True)
        checkpoint = CheckpointData(total_chunks=10, completed_chunks=15)
        assert checkpoint.is_complete() is True
    
    def test_get_remaining_chunks(self):
        """Test remaining chunks calculation."""
        # Test normal case
        checkpoint = CheckpointData(total_chunks=100, completed_chunks=25)
        assert checkpoint.get_remaining_chunks() == 75
        
        # Test complete
        checkpoint = CheckpointData(total_chunks=50, completed_chunks=50)
        assert checkpoint.get_remaining_chunks() == 0
        
        # Test over-completion (should return 0, not negative)
        checkpoint = CheckpointData(total_chunks=10, completed_chunks=15)
        assert checkpoint.get_remaining_chunks() == 0
        
        # Test zero total chunks
        checkpoint = CheckpointData(total_chunks=0, completed_chunks=0)
        assert checkpoint.get_remaining_chunks() == 0
    
    def test_checksum_deterministic(self):
        """Test that checksum calculation is deterministic."""
        checkpoint1 = CheckpointData(
            input_file_path="/test/file.docx",
            total_chunks=10,
            completed_chunks=5,
            translations={"chunk1": {"text": "test"}}
        )
        
        checkpoint2 = CheckpointData(
            input_file_path="/test/file.docx", 
            total_chunks=10,
            completed_chunks=5,
            translations={"chunk1": {"text": "test"}}
        )
        
        # Both should have the same checksum (ignoring timestamp and ID)
        checksum1 = checkpoint1.calculate_checksum()
        checksum2 = checkpoint2.calculate_checksum()
        assert checksum1 == checksum2