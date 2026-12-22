"""Checkpoint management for translation pipeline."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import List, Optional

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData


logger = logging.getLogger(__name__)


class CheckpointManager:
    """Manages checkpoint operations for translation pipeline.
    
    Handles checkpoint creation, saving, loading, and cleanup operations
    with integrity verification and error handling.
    """
    
    def __init__(self, settings: TranslationSettings, base_directory: Optional[Path] = None):
        """Initialize checkpoint manager.
        
        Args:
            settings: Translation settings containing checkpoint configuration
            base_directory: Base directory for checkpoint operations (defaults to current directory)
        """
        self.settings = settings
        self.base_directory = base_directory or Path.cwd()
        self.checkpoint_directory = self.base_directory / settings.checkpoint_directory
        
        # Create checkpoint directory if checkpoints are enabled
        if settings.enable_checkpoints:
            self.create_checkpoint_directory()
    
    def create_checkpoint_directory(self) -> None:
        """Create checkpoint directory structure if it doesn't exist.
        
        Creates the main checkpoint directory and ensures proper permissions.
        """
        try:
            self.checkpoint_directory.mkdir(parents=True, exist_ok=True)
            logger.info(f"Checkpoint directory initialized: {self.checkpoint_directory}")
        except Exception as e:
            logger.error(f"Failed to create checkpoint directory {self.checkpoint_directory}: {e}")
            raise
    
    def save_checkpoint(self, checkpoint_data: CheckpointData) -> Path:
        """Save checkpoint data to file.
        
        Args:
            checkpoint_data: Checkpoint data to save
            
        Returns:
            Path to the saved checkpoint file
            
        Raises:
            Exception: If checkpoint saving fails
        """
        if not self.settings.enable_checkpoints:
            logger.debug("Checkpoints disabled, skipping save")
            return Path()
        
        try:
            # Generate checkpoint filename based on input file and checkpoint ID
            input_filename = Path(checkpoint_data.input_file_path).stem
            checkpoint_filename = f"{input_filename}_{checkpoint_data.checkpoint_id}.json"
            checkpoint_path = self.checkpoint_directory / checkpoint_filename
            
            # Verify integrity before saving
            if not checkpoint_data.verify_integrity():
                logger.warning("Checkpoint data integrity verification failed, recalculating checksum")
                checkpoint_data.checksum = checkpoint_data.calculate_checksum()
            
            # Write checkpoint data atomically
            temp_path = checkpoint_path.with_suffix('.tmp')
            with temp_path.open('w', encoding='utf-8') as f:
                json.dump(checkpoint_data.to_dict(), f, indent=2, ensure_ascii=False)
            
            # Atomic rename
            temp_path.replace(checkpoint_path)
            
            logger.info(f"Checkpoint saved: {checkpoint_path}")
            logger.debug(f"Checkpoint progress: {checkpoint_data.completed_chunks}/{checkpoint_data.total_chunks} chunks")
            
            # Clean up old checkpoints if needed
            self.cleanup_old_checkpoints(checkpoint_data.input_file_path, self.settings.checkpoint_max_files)
            
            return checkpoint_path
            
        except Exception as e:
            logger.error(f"Failed to save checkpoint: {e}")
            # Clean up temporary file if it exists
            temp_path = self.checkpoint_directory / f"{input_filename}_{checkpoint_data.checkpoint_id}.tmp"
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            raise
    
    def load_checkpoint(self, checkpoint_file: Path) -> CheckpointData:
        """Load checkpoint data from file.
        
        Args:
            checkpoint_file: Path to checkpoint file
            
        Returns:
            Loaded checkpoint data
            
        Raises:
            Exception: If checkpoint loading or verification fails
        """
        try:
            if not checkpoint_file.exists():
                raise FileNotFoundError(f"Checkpoint file not found: {checkpoint_file}")
            
            with checkpoint_file.open('r', encoding='utf-8') as f:
                data = json.load(f)
            
            checkpoint_data = CheckpointData.from_dict(data)
            
            # Verify integrity
            if not checkpoint_data.verify_integrity():
                raise ValueError(f"Checkpoint integrity verification failed: {checkpoint_file}")
            
            logger.info(f"Checkpoint loaded: {checkpoint_file}")
            logger.debug(f"Checkpoint progress: {checkpoint_data.completed_chunks}/{checkpoint_data.total_chunks} chunks")
            
            return checkpoint_data
            
        except Exception as e:
            logger.error(f"Failed to load checkpoint {checkpoint_file}: {e}")
            raise
    
    def list_checkpoints(self, input_file_path: str) -> List[Path]:
        """List all checkpoint files for a given input file.
        
        Args:
            input_file_path: Path to the input file
            
        Returns:
            List of checkpoint file paths, sorted by modification time (newest first)
        """
        try:
            if not self.checkpoint_directory.exists():
                return []
            
            input_filename = Path(input_file_path).stem
            pattern = f"{input_filename}_*.json"
            
            checkpoint_files = list(self.checkpoint_directory.glob(pattern))
            
            # Sort by modification time (newest first)
            checkpoint_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            
            logger.debug(f"Found {len(checkpoint_files)} checkpoints for {input_file_path}")
            
            return checkpoint_files
            
        except Exception as e:
            logger.error(f"Failed to list checkpoints for {input_file_path}: {e}")
            return []
    
    def cleanup_old_checkpoints(self, input_file_path: str, max_files: int) -> None:
        """Clean up old checkpoint files, keeping only the most recent ones.
        
        Args:
            input_file_path: Path to the input file
            max_files: Maximum number of checkpoint files to retain
        """
        try:
            checkpoint_files = self.list_checkpoints(input_file_path)
            
            if len(checkpoint_files) <= max_files:
                return
            
            # Remove oldest files beyond the limit
            files_to_remove = checkpoint_files[max_files:]
            
            for file_path in files_to_remove:
                try:
                    file_path.unlink()
                    logger.debug(f"Removed old checkpoint: {file_path}")
                except Exception as e:
                    logger.warning(f"Failed to remove old checkpoint {file_path}: {e}")
            
            if files_to_remove:
                logger.info(f"Cleaned up {len(files_to_remove)} old checkpoint files")
                
        except Exception as e:
            logger.error(f"Failed to cleanup old checkpoints for {input_file_path}: {e}")
    
    def calculate_file_hash(self, file_path: Path) -> str:
        """Calculate SHA-256 hash of a file.
        
        Args:
            file_path: Path to the file
            
        Returns:
            SHA-256 hash of the file content
            
        Raises:
            Exception: If file reading fails
        """
        try:
            hash_sha256 = hashlib.sha256()
            
            with file_path.open('rb') as f:
                # Read file in chunks to handle large files efficiently
                for chunk in iter(lambda: f.read(8192), b""):
                    hash_sha256.update(chunk)
            
            return hash_sha256.hexdigest()
            
        except Exception as e:
            logger.error(f"Failed to calculate hash for {file_path}: {e}")
            raise
    
    def verify_checkpoint_integrity(self, checkpoint_data: CheckpointData) -> bool:
        """Verify the integrity of checkpoint data.
        
        Args:
            checkpoint_data: Checkpoint data to verify
            
        Returns:
            True if checkpoint data is valid and intact
        """
        try:
            # Verify basic structure
            if not checkpoint_data.checkpoint_id or not checkpoint_data.input_file_path:
                logger.warning("Checkpoint missing required fields")
                return False
            
            # Verify checksum integrity
            if not checkpoint_data.verify_integrity():
                logger.warning("Checkpoint checksum verification failed")
                return False
            
            # Verify progress consistency
            if checkpoint_data.completed_chunks < 0 or checkpoint_data.total_chunks < 0:
                logger.warning("Checkpoint has invalid progress values")
                return False
            
            if checkpoint_data.completed_chunks > checkpoint_data.total_chunks:
                logger.warning("Checkpoint completed chunks exceeds total chunks")
                return False
            
            # Verify translation cache consistency
            if len(checkpoint_data.translations) > checkpoint_data.completed_chunks:
                logger.warning("Checkpoint translation cache size exceeds completed chunks")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"Error verifying checkpoint integrity: {e}")
            return False
    
    def find_latest_checkpoint(self, input_file_path: str) -> Optional[CheckpointData]:
        """Find and load the latest checkpoint for an input file.
        
        Args:
            input_file_path: Path to the input file
            
        Returns:
            Latest checkpoint data, or None if no valid checkpoint found
        """
        try:
            checkpoint_files = self.list_checkpoints(input_file_path)
            
            if not checkpoint_files:
                logger.debug(f"No checkpoints found for {input_file_path}")
                return None
            
            # Try to load the most recent checkpoint
            for checkpoint_file in checkpoint_files:
                try:
                    checkpoint_data = self.load_checkpoint(checkpoint_file)
                    
                    # Verify the checkpoint is for the correct file
                    if checkpoint_data.input_file_path == input_file_path:
                        logger.info(f"Found latest checkpoint: {checkpoint_file}")
                        return checkpoint_data
                    else:
                        logger.warning(f"Checkpoint file path mismatch: {checkpoint_file}")
                        
                except Exception as e:
                    logger.warning(f"Failed to load checkpoint {checkpoint_file}: {e}")
                    continue
            
            logger.info(f"No valid checkpoints found for {input_file_path}")
            return None
            
        except Exception as e:
            logger.error(f"Error finding latest checkpoint for {input_file_path}: {e}")
            return None
    
    def is_checkpoint_valid_for_file(self, checkpoint_data: CheckpointData, input_file_path: Path) -> bool:
        """Check if a checkpoint is valid for the given input file.
        
        Args:
            checkpoint_data: Checkpoint data to validate
            input_file_path: Path to the input file
            
        Returns:
            True if checkpoint is valid for the file
        """
        try:
            # Check if file exists
            if not input_file_path.exists():
                logger.warning(f"Input file not found: {input_file_path}")
                return False
            
            # Calculate current file hash
            current_hash = self.calculate_file_hash(input_file_path)
            
            # Compare with checkpoint hash
            if checkpoint_data.input_file_hash != current_hash:
                logger.warning(f"File hash mismatch - file may have been modified since checkpoint")
                return False
            
            # Check path consistency
            if checkpoint_data.input_file_path != str(input_file_path):
                logger.info(f"File path changed from {checkpoint_data.input_file_path} to {input_file_path}")
                # This is not necessarily invalid, just update the path
                checkpoint_data.input_file_path = str(input_file_path)
            
            return True
            
        except Exception as e:
            logger.error(f"Error validating checkpoint for file {input_file_path}: {e}")
            return False