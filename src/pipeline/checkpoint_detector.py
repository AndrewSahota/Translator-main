"""Checkpoint detection and resume logic for translation pipeline."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData, CheckpointInfo
from src.pipeline.checkpoint_manager import CheckpointManager
from src.utils.logging import get_logger


logger = get_logger(__name__)


class CheckpointDetector:
    """Detects and validates existing checkpoints for resuming translation.
    
    Provides functionality for finding compatible checkpoints, validating their
    integrity, and presenting options to users for resume decisions.
    """
    
    def __init__(self, checkpoint_manager: CheckpointManager, settings: Optional[TranslationSettings] = None):
        """Initialize checkpoint detector.
        
        Args:
            checkpoint_manager: Manager for checkpoint operations
            settings: Translation settings for configuration
        """
        self._checkpoint_manager = checkpoint_manager
        self._settings = settings or TranslationSettings()
        self._logger = get_logger(self.__class__.__name__)
    
    def find_checkpoints(self, input_file_path: str) -> List[CheckpointInfo]:
        """Find all checkpoints for a given input file.
        
        Args:
            input_file_path: Path to the input file
            
        Returns:
            List of checkpoint information objects, sorted by timestamp (newest first)
        """
        try:
            checkpoint_files = self._checkpoint_manager.list_checkpoints(input_file_path)
            checkpoint_infos = []
            
            input_path = Path(input_file_path)
            current_file_hash = ""
            
            # Calculate current file hash if file exists
            if input_path.exists():
                try:
                    current_file_hash = self._checkpoint_manager.calculate_file_hash(input_path)
                except Exception as e:
                    self._logger.warning(f"Failed to calculate file hash for {input_file_path}: {e}")
            
            for checkpoint_file in checkpoint_files:
                try:
                    # Load checkpoint data to extract information
                    checkpoint_data = self._checkpoint_manager.load_checkpoint(checkpoint_file)
                    
                    # Validate checkpoint compatibility
                    is_compatible = self.validate_checkpoint_compatibility(checkpoint_data, current_file_hash)
                    file_hash_match = checkpoint_data.input_file_hash == current_file_hash
                    
                    # Estimate time saved
                    time_estimate = self._estimate_time_saved(checkpoint_data)
                    
                    # Create checkpoint info
                    checkpoint_info = CheckpointInfo(
                        checkpoint_file=checkpoint_file,
                        checkpoint_id=checkpoint_data.checkpoint_id,
                        timestamp=checkpoint_data.timestamp,
                        progress_percentage=checkpoint_data.get_progress_percentage(),
                        completed_chunks=checkpoint_data.completed_chunks,
                        total_chunks=checkpoint_data.total_chunks,
                        time_estimate_saved=time_estimate,
                        is_compatible=is_compatible,
                        file_hash_match=file_hash_match,
                        input_file_path=checkpoint_data.input_file_path,
                        input_file_hash=checkpoint_data.input_file_hash
                    )
                    
                    checkpoint_infos.append(checkpoint_info)
                    
                except Exception as e:
                    self._logger.warning(f"Failed to process checkpoint {checkpoint_file}: {e}")
                    continue
            
            # Sort by timestamp (newest first)
            checkpoint_infos.sort(key=lambda x: x.timestamp, reverse=True)
            
            self._logger.info(f"Found {len(checkpoint_infos)} checkpoints for {input_file_path}")
            return checkpoint_infos
            
        except Exception as e:
            self._logger.error(f"Failed to find checkpoints for {input_file_path}: {e}")
            return []
    
    def get_best_checkpoint(self, input_file_path: str, input_file_hash: str) -> Optional[CheckpointData]:
        """Get the best checkpoint for resuming translation.
        
        Args:
            input_file_path: Path to the input file
            input_file_hash: SHA-256 hash of the input file
            
        Returns:
            Best checkpoint data for resuming, or None if no suitable checkpoint found
        """
        try:
            checkpoint_infos = self.find_checkpoints(input_file_path)
            
            if not checkpoint_infos:
                self._logger.debug(f"No checkpoints available for {input_file_path}")
                return None
            
            # Filter to compatible checkpoints with hash match
            compatible_checkpoints = [
                info for info in checkpoint_infos
                if info.is_compatible and info.file_hash_match and info.should_recommend_resume()
            ]
            
            if not compatible_checkpoints:
                self._logger.info(f"No compatible checkpoints found for {input_file_path}")
                return None
            
            # Select the most recent compatible checkpoint
            best_checkpoint_info = compatible_checkpoints[0]  # Already sorted by timestamp
            
            # Load the full checkpoint data
            checkpoint_data = self._checkpoint_manager.load_checkpoint(best_checkpoint_info.checkpoint_file)
            
            self._logger.info(
                f"Selected best checkpoint: {best_checkpoint_info.checkpoint_id} "
                f"({best_checkpoint_info.completed_chunks}/{best_checkpoint_info.total_chunks} chunks, "
                f"{best_checkpoint_info.progress_percentage:.1f}%)"
            )
            
            return checkpoint_data
            
        except Exception as e:
            self._logger.error(f"Failed to get best checkpoint for {input_file_path}: {e}")
            return None
    
    def validate_checkpoint_compatibility(self, checkpoint: CheckpointData, input_file_hash: str) -> bool:
        """Validate if a checkpoint is compatible with the current input file.
        
        Args:
            checkpoint: Checkpoint data to validate
            input_file_hash: Current input file hash
            
        Returns:
            True if checkpoint is compatible with current file
        """
        try:
            # Basic integrity check
            if not self._checkpoint_manager.verify_checkpoint_integrity(checkpoint):
                self._logger.warning(f"Checkpoint {checkpoint.checkpoint_id} failed integrity check")
                return False
            
            # Check if file hash matches (strict compatibility)
            if input_file_hash and checkpoint.input_file_hash != input_file_hash:
                self._logger.info(
                    f"File hash mismatch for checkpoint {checkpoint.checkpoint_id}: "
                    f"expected {input_file_hash[:8]}..., got {checkpoint.input_file_hash[:8]}..."
                )
                # Note: Still return True for compatibility, but file_hash_match will be False
                # This allows user to decide whether to proceed with potentially modified file
                
            # Check if checkpoint has meaningful progress
            if checkpoint.completed_chunks <= 0:
                self._logger.debug(f"Checkpoint {checkpoint.checkpoint_id} has no completed chunks")
                return False
            
            # Check if checkpoint is not already complete
            if checkpoint.is_complete():
                self._logger.debug(f"Checkpoint {checkpoint.checkpoint_id} is already complete")
                return False
            
            # Additional compatibility checks could be added here:
            # - Settings version compatibility
            # - Glossary compatibility
            # - Translation model compatibility
            
            return True
            
        except Exception as e:
            self._logger.error(f"Error validating checkpoint compatibility: {e}")
            return False
    
    def prompt_user_for_checkpoint_selection(self, checkpoints: List[CheckpointInfo], force_mode: Optional[str] = None) -> Optional[CheckpointData]:
        """Prompt user to select a checkpoint for resuming translation.
        
        Args:
            checkpoints: List of available checkpoints
            force_mode: Optional force mode ('auto', 'skip', or None for interactive)
            
        Returns:
            Selected checkpoint data, or None if user declines or no valid selection
        """
        if not checkpoints:
            return None
        
        try:
            # Filter to recommended checkpoints first
            recommended_checkpoints = [cp for cp in checkpoints if cp.should_recommend_resume()]
            
            if not recommended_checkpoints:
                print("ℹ️  No compatible checkpoints found for resume")
                return None
            
            best_checkpoint = recommended_checkpoints[0]  # Already sorted by timestamp
            
            # Handle force modes
            if force_mode == 'auto':
                print(f"🔄 Auto-resuming from checkpoint {best_checkpoint.checkpoint_id}")
                return self._checkpoint_manager.load_checkpoint(best_checkpoint.checkpoint_file)
            elif force_mode == 'skip':
                print("⏭️  Skipping checkpoint resume (forced fresh start)")
                return None
            
            # Interactive prompt display
            self._display_checkpoint_prompt(best_checkpoint)
            
            # Get user input
            while True:
                try:
                    response = input("\nResume from this checkpoint? [Y/n]: ").strip().lower()
                    
                    if response in ['', 'y', 'yes']:
                        print(f"✅ Resuming from checkpoint {best_checkpoint.checkpoint_id}")
                        return self._checkpoint_manager.load_checkpoint(best_checkpoint.checkpoint_file)
                    elif response in ['n', 'no']:
                        print("⏭️  Starting fresh translation")
                        return None
                    else:
                        print("Please enter 'y' for yes or 'n' for no")
                        continue
                        
                except KeyboardInterrupt:
                    print("\n❌ Operation cancelled by user")
                    return None
                except EOFError:
                    print("\n⏭️  No input received, starting fresh translation")
                    return None
            
        except Exception as e:
            self._logger.error(f"Error in checkpoint selection: {e}")
            return None
    
    def _display_checkpoint_prompt(self, checkpoint: CheckpointInfo) -> None:
        """Display beautiful checkpoint selection interface."""
        print("\n╭─ 🔄 CHECKPOINT FOUND ─────────────────────────────────╮")
        print("│                                                       │")
        
        # Progress line with padding
        progress_text = f"📊 Progress: {checkpoint.format_progress_display()}"
        padding = 55 - len(progress_text)
        print(f"│  {progress_text}{' ' * padding}│")
        
        # Created timestamp line
        created_text = f"📅 Created:  {checkpoint.format_timestamp_display()}"
        padding = 55 - len(created_text)
        print(f"│  {created_text}{' ' * padding}│")
        
        # Time saved line
        if checkpoint.time_estimate_saved:
            time_text = f"⏱️  Time Saved: ~{checkpoint.time_estimate_saved} of translation work"
            if len(time_text) > 53:
                time_text = f"⏱️  Time Saved: ~{checkpoint.time_estimate_saved}"
            padding = 55 - len(time_text)
            print(f"│  {time_text}{' ' * padding}│")
            
            # Cost estimate
            if checkpoint.completed_chunks > 0:
                cost_saved = checkpoint.completed_chunks * 0.003
                cost_text = f"💰 Cost Saved: ~${cost_saved:.2f} in API calls"
                padding = 55 - len(cost_text)
                print(f"│  {cost_text}{' ' * padding}│")
        
        print("│                                                       │")
        print("│  This checkpoint is compatible with your input file   │")
        print("│  and can resume translation from where it left off.  │")
        print("│                                                       │")
        print("╰───────────────────────────────────────────────────────╯")
    
    def display_multiple_checkpoints(self, checkpoints: List[CheckpointInfo]) -> Optional[CheckpointData]:
        """Display and allow selection from multiple checkpoints."""
        if not checkpoints:
            return None
            
        print("\n📋 Multiple checkpoints found:")
        print("=" * 60)
        
        # Display up to 5 most recent checkpoints
        display_checkpoints = checkpoints[:5]
        
        for i, checkpoint in enumerate(display_checkpoints, 1):
            status = "✅" if checkpoint.is_compatible and checkpoint.file_hash_match else "⚠️"
            print(f"\n{i}. {status} {checkpoint.checkpoint_id[:8]}...")
            print(f"   📅 {checkpoint.format_timestamp_display()}")
            print(f"   📊 {checkpoint.format_progress_display()}")
            if checkpoint.time_estimate_saved:
                print(f"   ⏱️  Saves ~{checkpoint.time_estimate_saved}")
            if not checkpoint.file_hash_match:
                print(f"   ⚠️  File may have been modified")
        
        print(f"\n0. Start fresh (ignore checkpoints)")
        
        # Get user selection
        while True:
            try:
                response = input(f"\nSelect checkpoint (1-{len(display_checkpoints)}) or 0 for fresh start: ").strip()
                
                if response == '0':
                    print("⏭️  Starting fresh translation")
                    return None
                
                try:
                    choice = int(response)
                    if 1 <= choice <= len(display_checkpoints):
                        selected = display_checkpoints[choice - 1]
                        print(f"✅ Selected checkpoint {selected.checkpoint_id}")
                        return self._checkpoint_manager.load_checkpoint(selected.checkpoint_file)
                    else:
                        print(f"Please enter a number between 0 and {len(display_checkpoints)}")
                        continue
                except ValueError:
                    print("Please enter a valid number")
                    continue
                    
            except KeyboardInterrupt:
                print("\n❌ Operation cancelled by user")
                return None
            except EOFError:
                print("\n⏭️  No input received, starting fresh translation")
                return None
    
    def should_resume(self, input_file_path: str, input_file_hash: str, checkpoint_config: Optional[dict] = None) -> Tuple[bool, Optional[CheckpointData]]:
        """Determine if translation should resume from a checkpoint.
        
        Args:
            input_file_path: Path to the input file
            input_file_hash: SHA-256 hash of the input file
            checkpoint_config: Configuration from CLI arguments
            
        Returns:
            Tuple of (should_resume, checkpoint_data_or_none)
        """
        try:
            # Initialize config with defaults
            config = checkpoint_config or {}
            
            # Check if checkpoints are disabled
            if not self._settings.enable_checkpoints or config.get('disable_checkpoints', False):
                self._logger.debug("Checkpoints disabled, not resuming")
                return False, None
            
            # Handle force no resume
            if config.get('force_no_resume', False):
                self._logger.info("Resume disabled by --no-resume flag")
                return False, None
            
            # Handle specific checkpoint file
            if config.get('specific_checkpoint_file'):
                try:
                    checkpoint_data = self._checkpoint_manager.load_checkpoint(config['specific_checkpoint_file'])
                    self._logger.info(f"Resuming from specific checkpoint file: {config['specific_checkpoint_file']}")
                    return True, checkpoint_data
                except Exception as e:
                    self._logger.error(f"Failed to load specific checkpoint: {e}")
                    return False, None
            
            # Find available checkpoints
            checkpoints = self.find_checkpoints(input_file_path)
            
            if not checkpoints:
                print("ℹ️  No checkpoints found for this file")
                return False, None
            
            # Determine force mode
            force_mode = None
            if config.get('force_resume', False):
                force_mode = 'auto'
            elif config.get('force_no_resume', False):
                force_mode = 'skip'
            
            # Try to get best checkpoint automatically
            best_checkpoint = self.get_best_checkpoint(input_file_path, input_file_hash)
            
            if not best_checkpoint:
                # If no automatically compatible checkpoint, check if we have any checkpoints
                if len(checkpoints) > 1:
                    # Multiple checkpoints available, let user choose
                    checkpoint_data = self.display_multiple_checkpoints(checkpoints)
                    if checkpoint_data:
                        return True, checkpoint_data
                    else:
                        return False, None
                else:
                    # Single checkpoint that's not automatically compatible
                    checkpoint_data = self.prompt_user_for_checkpoint_selection(checkpoints, force_mode)
                    if checkpoint_data:
                        return True, checkpoint_data
                    else:
                        return False, None
            else:
                # Auto-compatible checkpoint found
                if force_mode == 'skip':
                    return False, None
                elif force_mode == 'auto':
                    self._logger.info(f"Auto-resuming with best checkpoint {best_checkpoint.checkpoint_id}")
                    return True, best_checkpoint
                else:
                    # Interactive prompt for best checkpoint
                    checkpoint_data = self.prompt_user_for_checkpoint_selection([self._create_checkpoint_info(best_checkpoint)], force_mode)
                    if checkpoint_data:
                        return True, checkpoint_data
                    else:
                        return False, None
                
        except Exception as e:
            self._logger.error(f"Error determining resume status: {e}")
            return False, None
    
    def _create_checkpoint_info(self, checkpoint_data: CheckpointData) -> CheckpointInfo:
        """Create CheckpointInfo from CheckpointData for display."""
        from pathlib import Path
        return CheckpointInfo(
            checkpoint_file=Path(""),  # Will be set properly in real usage
            checkpoint_id=checkpoint_data.checkpoint_id,
            timestamp=checkpoint_data.timestamp,
            progress_percentage=checkpoint_data.get_progress_percentage(),
            completed_chunks=checkpoint_data.completed_chunks,
            total_chunks=checkpoint_data.total_chunks,
            time_estimate_saved=self._estimate_time_saved(checkpoint_data),
            is_compatible=True,
            file_hash_match=True,
            input_file_path=checkpoint_data.input_file_path,
            input_file_hash=checkpoint_data.input_file_hash
        )
    
    def _estimate_time_saved(self, checkpoint: CheckpointData) -> Optional[str]:
        """Estimate time saved by using this checkpoint.
        
        Args:
            checkpoint: Checkpoint data
            
        Returns:
            Human-readable time estimate string, or None
        """
        try:
            if checkpoint.completed_chunks <= 0:
                return None
            
            # Rough estimate: 3 seconds per chunk (includes API calls, processing, etc.)
            avg_seconds_per_chunk = 3.0
            total_seconds_saved = checkpoint.completed_chunks * avg_seconds_per_chunk
            
            if total_seconds_saved < 60:
                return f"{int(total_seconds_saved)}s"
            elif total_seconds_saved < 3600:
                minutes = int(total_seconds_saved / 60)
                return f"{minutes}m"
            else:
                hours = int(total_seconds_saved / 3600)
                minutes = int((total_seconds_saved % 3600) / 60)
                return f"{hours}h {minutes}m"
                
        except Exception:
            return None