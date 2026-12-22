"""Translation cache for in-memory translation storage and checkpoint management."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Dict, Optional, Any
from dataclasses import dataclass

from src.config.settings import TranslationSettings
from src.pipeline.checkpoint_manager import CheckpointManager
from src.models.checkpoint import CheckpointData
from src.utils.logging import get_logger


logger = get_logger(__name__)


@dataclass
class TranslationMetadata:
    """Metadata associated with a cached translation."""
    timestamp: datetime
    tokens_used: int
    retry_count: int


class TranslationCache:
    """
    In-memory translation cache with checkpoint creation capabilities.
    
    Provides thread-safe operations for storing translations, tracking progress,
    and creating checkpoints at specified intervals during the translation process.
    """
    
    def __init__(self, checkpoint_manager: CheckpointManager, settings: TranslationSettings):
        """Initialize translation cache.
        
        Args:
            checkpoint_manager: Manager for checkpoint operations
            settings: Translation settings containing checkpoint configuration
        """
        self._checkpoint_manager = checkpoint_manager
        self._settings = settings
        self._translations: Dict[str, Dict[str, Any]] = {}
        self._completed_count = 0
        self._total_chunks = 0
        self._last_checkpoint_count = 0
        self._lock = threading.RLock()  # Reentrant lock for thread safety
        self._logger = get_logger(self.__class__.__name__)
        
        # Initialize checkpoint creation tracking
        self._checkpoint_creation_enabled = settings.enable_checkpoints
        self._checkpoint_interval = settings.checkpoint_interval
        
        if self._checkpoint_creation_enabled:
            self._logger.info(
                "Translation cache initialized with checkpointing enabled (interval: %d chunks)",
                self._checkpoint_interval
            )
        else:
            self._logger.info("Translation cache initialized with checkpointing disabled")
    
    def add_translation(self, chunk_id: str, translation_result: dict) -> None:
        """Add a completed translation to the cache.
        
        Args:
            chunk_id: Unique identifier for the chunk
            translation_result: Translation result containing translation text and metadata
        """
        with self._lock:
            # Store minimal but complete translation data
            cache_entry = {
                "chunk_id": chunk_id,
                "translation": translation_result.get("translation", ""),
                "metadata": {
                    "timestamp": datetime.now().isoformat(),
                    "tokens_used": translation_result.get("tokens_used", 0),
                    "retry_count": translation_result.get("retry_count", 0)
                }
            }
            
            # Only increment if this is a new translation
            if chunk_id not in self._translations:
                self._completed_count += 1
                self._logger.debug(
                    "Added translation for chunk %s (%d/%d completed)",
                    chunk_id, self._completed_count, self._total_chunks
                )
            else:
                self._logger.debug("Updated existing translation for chunk %s", chunk_id)
            
            self._translations[chunk_id] = cache_entry
    
    def get_translation(self, chunk_id: str) -> Optional[dict]:
        """Get a cached translation by chunk ID.
        
        Args:
            chunk_id: Unique identifier for the chunk
            
        Returns:
            Cached translation data or None if not found
        """
        with self._lock:
            return self._translations.get(chunk_id)
    
    def has_translation(self, chunk_id: str) -> bool:
        """Check if a translation exists in the cache.
        
        Args:
            chunk_id: Unique identifier for the chunk
            
        Returns:
            True if translation exists in cache
        """
        with self._lock:
            return chunk_id in self._translations
    
    def get_completed_count(self) -> int:
        """Get the number of completed translations.
        
        Returns:
            Number of completed translations
        """
        with self._lock:
            return self._completed_count
    
    def set_total_chunks(self, total: int) -> None:
        """Set the total number of chunks to be translated.
        
        Args:
            total: Total number of chunks in the document
        """
        with self._lock:
            self._total_chunks = total
            self._logger.info("Set total chunks to %d", total)
    
    def should_create_checkpoint(self) -> bool:
        """Check if a checkpoint should be created based on current progress.
        
        Returns:
            True if checkpoint should be created
        """
        if not self._checkpoint_creation_enabled:
            return False
            
        with self._lock:
            chunks_since_last_checkpoint = self._completed_count - self._last_checkpoint_count
            should_create = chunks_since_last_checkpoint >= self._checkpoint_interval
            
            if should_create:
                self._logger.debug(
                    "Checkpoint creation triggered: %d chunks completed since last checkpoint",
                    chunks_since_last_checkpoint
                )
            
            return should_create
    
    def create_checkpoint(self, input_file_path: str, input_file_hash: str, 
                         glossary_path: Optional[str] = None) -> Optional[str]:
        """Create a checkpoint with current translation state.
        
        Args:
            input_file_path: Path to the input file being translated
            input_file_hash: SHA-256 hash of the input file
            glossary_path: Optional path to glossary file
            
        Returns:
            Checkpoint ID if creation successful, None otherwise
        """
        if not self._checkpoint_creation_enabled:
            self._logger.debug("Checkpoint creation disabled, skipping")
            return None
            
        try:
            with self._lock:
                # Create checkpoint data
                checkpoint_data = CheckpointData(
                    input_file_path=input_file_path,
                    input_file_hash=input_file_hash,
                    total_chunks=self._total_chunks,
                    completed_chunks=self._completed_count,
                    last_chunk_index=self._completed_count - 1 if self._completed_count > 0 else -1,
                    translations=self._translations.copy(),  # Create a copy for thread safety
                    glossary_path=glossary_path,
                    settings_snapshot=self._create_settings_snapshot()
                )
                
                # Save checkpoint
                checkpoint_path = self._checkpoint_manager.save_checkpoint(checkpoint_data)
                
                # Update last checkpoint count
                self._last_checkpoint_count = self._completed_count
                
                self._logger.info(
                    "Created checkpoint %s: %d/%d chunks completed (%.1f%%)",
                    checkpoint_data.checkpoint_id,
                    self._completed_count,
                    self._total_chunks,
                    checkpoint_data.get_progress_percentage()
                )
                
                return checkpoint_data.checkpoint_id
                
        except Exception as e:
            self._logger.error("Failed to create checkpoint: %s", e)
            return None
    
    def get_progress_info(self) -> dict:
        """Get detailed progress information.
        
        Returns:
            Dictionary containing progress statistics
        """
        with self._lock:
            progress_percentage = (
                (self._completed_count / self._total_chunks * 100.0) 
                if self._total_chunks > 0 else 0.0
            )
            
            return {
                "completed_chunks": self._completed_count,
                "total_chunks": self._total_chunks,
                "remaining_chunks": max(0, self._total_chunks - self._completed_count),
                "progress_percentage": progress_percentage,
                "last_checkpoint_count": self._last_checkpoint_count,
                "chunks_since_last_checkpoint": self._completed_count - self._last_checkpoint_count,
                "cache_size": len(self._translations),
                "checkpoint_enabled": self._checkpoint_creation_enabled
            }
    
    def get_cache_hit_rate(self, total_requests: int) -> float:
        """Calculate cache hit rate for efficiency tracking.
        
        Args:
            total_requests: Total number of translation requests made
            
        Returns:
            Cache hit rate as percentage (0.0 to 100.0)
        """
        if total_requests == 0:
            return 0.0
            
        with self._lock:
            cache_hits = len(self._translations)
            return (cache_hits / total_requests) * 100.0
    
    def clear_cache(self) -> None:
        """Clear all cached translations and reset counters.
        
        Warning: This will lose all cached translation progress.
        """
        with self._lock:
            self._translations.clear()
            self._completed_count = 0
            self._last_checkpoint_count = 0
            self._logger.info("Translation cache cleared")
    
    def load_from_checkpoint(self, checkpoint_data: CheckpointData) -> None:
        """Load cached translations from checkpoint data.
        
        Args:
            checkpoint_data: Checkpoint data to load from
        """
        try:
            with self._lock:
                self._translations = checkpoint_data.translations.copy()
                self._completed_count = checkpoint_data.completed_chunks
                self._total_chunks = checkpoint_data.total_chunks
                self._last_checkpoint_count = checkpoint_data.completed_chunks  # Start from checkpoint
                
                self._logger.info(
                    "Loaded %d translations from checkpoint (progress: %d/%d, %.1f%%)",
                    len(self._translations),
                    self._completed_count,
                    self._total_chunks,
                    checkpoint_data.get_progress_percentage()
                )
                
        except Exception as e:
            self._logger.error("Failed to load checkpoint data: %s", e)
            raise
    
    def restore_from_checkpoint(self, checkpoint_data: CheckpointData) -> None:
        """Restore translation cache state from checkpoint data.
        
        This is an alias for load_from_checkpoint for consistency with Phase 3 requirements.
        
        Args:
            checkpoint_data: Checkpoint data to restore from
        """
        self.load_from_checkpoint(checkpoint_data)
    
    def get_completed_chunk_ids(self) -> set:
        """Get set of chunk IDs that are already completed.
        
        Returns:
            Set of chunk IDs that have been successfully translated
        """
        with self._lock:
            return set(self._translations.keys())
    
    def is_chunk_completed(self, chunk_id: str) -> bool:
        """Check if specific chunk is already completed.
        
        Args:
            chunk_id: Unique identifier for the chunk
            
        Returns:
            True if chunk has been translated and is in cache
        """
        with self._lock:
            return chunk_id in self._translations
    
    def get_completed_translations(self) -> dict:
        """Get all completed translations as a dictionary.
        
        Returns:
            Dictionary mapping chunk_id to translation data
        """
        with self._lock:
            return self._translations.copy()
    
    def mark_chunk_completed(self, chunk_id: str, translation_result: dict) -> None:
        """Mark a chunk as completed with its translation result.
        
        This is an alias for add_translation for consistency.
        
        Args:
            chunk_id: Unique identifier for the chunk
            translation_result: Translation result containing translation text and metadata
        """
        self.add_translation(chunk_id, translation_result)
    
    def get_resume_statistics(self) -> dict:
        """Get statistics about resume operation for logging.
        
        Returns:
            Dictionary containing resume-related statistics
        """
        with self._lock:
            return {
                "completed_chunks": self._completed_count,
                "total_chunks": self._total_chunks,
                "cached_translations": len(self._translations),
                "progress_percentage": (self._completed_count / self._total_chunks * 100.0) if self._total_chunks > 0 else 0.0,
                "remaining_chunks": max(0, self._total_chunks - self._completed_count),
                "last_checkpoint_count": self._last_checkpoint_count,
                "chunks_since_last_checkpoint": self._completed_count - self._last_checkpoint_count
            }
    
    def _create_settings_snapshot(self) -> dict:
        """Create a snapshot of relevant settings for checkpoint storage.
        
        Returns:
            Dictionary containing settings snapshot
        """
        return {
            "checkpoint_interval": self._settings.checkpoint_interval,
            "enable_checkpoints": self._settings.enable_checkpoints,
            "max_retries": self._settings.max_retries,
            "translation_temperature": self._settings.translation_temperature,
            "gpt5_model": self._settings.gpt5_model
        }
    
    def __len__(self) -> int:
        """Return the number of cached translations."""
        with self._lock:
            return len(self._translations)
    
    def __contains__(self, chunk_id: str) -> bool:
        """Check if chunk_id is in cache using 'in' operator."""
        return self.has_translation(chunk_id)