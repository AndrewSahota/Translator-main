"""Data structures for translation checkpoint system."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import uuid


@dataclass
class CheckpointData:
    """Data structure for storing translation checkpoint information.
    
    Contains all necessary state to resume translation from a specific point,
    including progress tracking, translation cache, and integrity verification.
    """
    
    # Core checkpoint information
    checkpoint_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.now)
    input_file_path: str = ""
    input_file_hash: str = ""
    
    # Translation progress
    total_chunks: int = 0
    completed_chunks: int = 0
    last_chunk_index: int = -1
    
    # Translation cache (chunk_id -> translation_result)
    translations: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    
    # Pipeline state
    glossary_path: Optional[str] = None
    settings_snapshot: Dict[str, Any] = field(default_factory=dict)
    
    # Integrity verification
    checksum: str = ""
    
    def __post_init__(self):
        """Calculate checksum after initialization if not provided."""
        if not self.checksum:
            self.checksum = self.calculate_checksum()
    
    def calculate_checksum(self) -> str:
        """Calculate integrity checksum for the checkpoint data.
        
        Returns:
            SHA-256 hash of critical checkpoint data
        """
        # Create a deterministic representation of the checkpoint
        checksum_data = {
            "input_file_path": self.input_file_path,
            "input_file_hash": self.input_file_hash,
            "total_chunks": self.total_chunks,
            "completed_chunks": self.completed_chunks,
            "last_chunk_index": self.last_chunk_index,
            "translations": self.translations,
            "glossary_path": self.glossary_path,
            "settings_snapshot": self.settings_snapshot
        }
        
        # Convert to JSON string for consistent hashing
        json_str = json.dumps(checksum_data, sort_keys=True, separators=(',', ':'))
        
        # Calculate SHA-256 hash
        return hashlib.sha256(json_str.encode('utf-8')).hexdigest()
    
    def verify_integrity(self) -> bool:
        """Verify the integrity of checkpoint data.
        
        Returns:
            True if checksum matches, False otherwise
        """
        return self.checksum == self.calculate_checksum()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert checkpoint data to dictionary for serialization.
        
        Returns:
            Dictionary representation of checkpoint data
        """
        return {
            "checkpoint_id": self.checkpoint_id,
            "timestamp": self.timestamp.isoformat(),
            "input_file_path": self.input_file_path,
            "input_file_hash": self.input_file_hash,
            "total_chunks": self.total_chunks,
            "completed_chunks": self.completed_chunks,
            "last_chunk_index": self.last_chunk_index,
            "translations": self.translations,
            "glossary_path": self.glossary_path,
            "settings_snapshot": self.settings_snapshot,
            "checksum": self.checksum
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CheckpointData":
        """Create checkpoint data from dictionary representation.
        
        Args:
            data: Dictionary containing checkpoint data
            
        Returns:
            CheckpointData instance
        """
        # Parse timestamp
        timestamp = datetime.fromisoformat(data["timestamp"])
        
        # Create instance with explicit checksum to avoid recalculation
        instance = cls(
            checkpoint_id=data["checkpoint_id"],
            timestamp=timestamp,
            input_file_path=data["input_file_path"],
            input_file_hash=data["input_file_hash"],
            total_chunks=data["total_chunks"],
            completed_chunks=data["completed_chunks"],
            last_chunk_index=data["last_chunk_index"],
            translations=data["translations"],
            glossary_path=data.get("glossary_path"),
            settings_snapshot=data.get("settings_snapshot", {}),
            checksum=data["checksum"]
        )
        
        return instance
    
    def get_progress_percentage(self) -> float:
        """Calculate translation progress percentage.
        
        Returns:
            Progress percentage (0.0 to 100.0)
        """
        if self.total_chunks == 0:
            return 0.0
        return (self.completed_chunks / self.total_chunks) * 100.0
    
    def is_complete(self) -> bool:
        """Check if translation is complete.
        
        Returns:
            True if all chunks are completed
        """
        return self.completed_chunks >= self.total_chunks and self.total_chunks > 0
    
    def get_remaining_chunks(self) -> int:
        """Get number of remaining chunks to translate.
        
        Returns:
            Number of chunks remaining
        """
        return max(0, self.total_chunks - self.completed_chunks)


@dataclass
class CheckpointInfo:
    """Summary information about a checkpoint for user display and selection.
    
    This class provides essential information about a checkpoint without loading
    the full checkpoint data, making it efficient for listing and user interaction.
    """
    
    # File information
    checkpoint_file: Path
    checkpoint_id: str
    
    # Progress information
    timestamp: datetime
    progress_percentage: float
    completed_chunks: int
    total_chunks: int
    
    # User-friendly information
    time_estimate_saved: Optional[str] = None
    is_compatible: bool = True
    file_hash_match: bool = True
    
    # Source file information
    input_file_path: str = ""
    input_file_hash: str = ""
    
    def get_remaining_chunks(self) -> int:
        """Get number of remaining chunks to translate.
        
        Returns:
            Number of chunks remaining
        """
        return max(0, self.total_chunks - self.completed_chunks)
    
    def format_progress_display(self) -> str:
        """Format progress information for user display.
        
        Returns:
            Formatted progress string like "4,250/7,628 chunks (55.7%)"
        """
        return f"{self.completed_chunks:,}/{self.total_chunks:,} chunks ({self.progress_percentage:.1f}%)"
    
    def format_timestamp_display(self) -> str:
        """Format timestamp for user display.
        
        Returns:
            Human-readable timestamp string
        """
        return self.timestamp.strftime("%Y-%m-%d %H:%M:%S")
    
    def get_status_indicators(self) -> str:
        """Get status indicators for checkpoint compatibility.
        
        Returns:
            String with status icons/indicators
        """
        indicators = []
        
        if self.is_compatible and self.file_hash_match:
            indicators.append("✅")  # Compatible and hash matches
        elif self.is_compatible:
            indicators.append("⚠️")   # Compatible but hash mismatch
        else:
            indicators.append("❌")  # Not compatible
            
        if self.progress_percentage >= 100.0:
            indicators.append("🎉")  # Complete
        elif self.progress_percentage >= 50.0:
            indicators.append("🔄")  # In progress (>50%)
        else:
            indicators.append("🟡")  # Early progress
            
        return " ".join(indicators)
    
    def estimate_time_saved_minutes(self, avg_seconds_per_chunk: float = 3.0) -> Optional[int]:
        """Estimate time saved by using this checkpoint in minutes.
        
        Args:
            avg_seconds_per_chunk: Average seconds per chunk for estimation
            
        Returns:
            Estimated minutes saved, or None if cannot estimate
        """
        if not self.is_compatible or self.completed_chunks <= 0:
            return None
            
        total_seconds_saved = self.completed_chunks * avg_seconds_per_chunk
        return int(total_seconds_saved / 60)
    
    def should_recommend_resume(self) -> bool:
        """Determine if this checkpoint should be recommended for resume.
        
        Returns:
            True if checkpoint is a good candidate for resuming
        """
        return (
            self.is_compatible and
            self.file_hash_match and
            self.completed_chunks > 0 and
            self.progress_percentage < 100.0 and
            self.get_remaining_chunks() > 0
        )