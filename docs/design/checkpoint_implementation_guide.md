# Checkpoint System Implementation Guide

## Implementation Phases

### Phase 1: Core Infrastructure (Priority: Critical)
**Estimated Effort**: 3-4 days
**Dependencies**: None

1. **Create CheckpointManager Class**
   - File: `src/pipeline/checkpoint_manager.py`
   - Handles checkpoint file I/O, validation, and cleanup
   - Integration with existing settings system

2. **Extend TranslationSettings**
   - Add checkpoint configuration parameters to `src/config/settings.py`
   - Environment variable support for all checkpoint settings

3. **Basic Checkpoint Data Models** 
   - File: `src/models/checkpoint.py`
   - Pydantic models for checkpoint data structure and validation

### Phase 2: Translation Cache System (Priority: Critical)
**Estimated Effort**: 2-3 days  
**Dependencies**: Phase 1

1. **TranslationCache Implementation**
   - File: `src/translation/translation_cache.py`
   - In-memory storage with serialization capabilities
   - Thread-safe operations for concurrent access

2. **Integration with GptTranslator**
   - Modify `translate_chunks()` method to use cache
   - Checkpoint creation at specified intervals
   - Resume logic from specific chunk indices

### Phase 3: Resume Detection & Recovery (Priority: High)
**Estimated Effort**: 2-3 days
**Dependencies**: Phase 1, 2

1. **CheckpointDetector Implementation**
   - File: `src/pipeline/checkpoint_detector.py`
   - Automatic checkpoint discovery and validation
   - User prompt integration

2. **Pipeline Integration**
   - Modify `TranslationPipeline.run()` to support resume
   - Checkpoint cleanup and management
   - Error recovery workflows

### Phase 4: CLI Integration & User Experience (Priority: High) 
**Estimated Effort**: 1-2 days
**Dependencies**: Phase 1, 2, 3

1. **CLI Argument Extensions**
   - Add `--resume`, `--checkpoint-file`, `--no-checkpoints` options
   - Interactive prompts for resume decisions
   - Progress reporting enhancements

2. **User Interface Polish**
   - Clear progress indicators
   - Informative error messages
   - Checkpoint status reporting

### Phase 5: Advanced Error Handling (Priority: Medium)
**Estimated Effort**: 2-3 days
**Dependencies**: All previous phases

1. **Corruption Detection & Recovery**
   - Multiple checkpoint validation strategies
   - Automatic fallback mechanisms
   - Integrity verification algorithms

2. **Edge Case Handling**
   - Document modification detection
   - Settings change validation
   - Partial failure recovery

### Phase 6: Testing & Documentation (Priority: High)
**Estimated Effort**: 2-3 days
**Dependencies**: All previous phases

1. **Comprehensive Test Suite**
   - Unit tests for all checkpoint components
   - Integration tests for resume scenarios
   - Failure simulation and recovery tests

2. **Documentation & Examples**
   - User guide for checkpoint functionality
   - Developer documentation for extending system
   - Troubleshooting guide

## Detailed Component Specifications

### 1. CheckpointManager Class

```python
# src/pipeline/checkpoint_manager.py

from pathlib import Path
from typing import Dict, List, Optional
import json
import hashlib
from datetime import datetime

from src.config.settings import TranslationSettings
from src.models.checkpoint import CheckpointData, CheckpointMetadata
from src.utils.logging import get_logger

class CheckpointManager:
    """Manages checkpoint creation, validation, and cleanup operations."""
    
    def __init__(self, 
                 input_path: Path,
                 output_path: Optional[Path] = None,
                 settings: Optional[TranslationSettings] = None):
        self._input_path = input_path
        self._output_path = output_path or self._default_output_path()
        self._settings = settings or TranslationSettings()
        self._checkpoint_dir = self._resolve_checkpoint_directory()
        self._logger = get_logger(self.__class__.__name__)
        
    def save_checkpoint(self,
                       chunk_index: int,
                       translations: Dict[str, str],
                       chunks: List[Any],
                       document_metadata: Optional[Dict] = None,
                       rate_limit_stats: Optional[Dict] = None) -> Path:
        """Save current translation state to checkpoint file."""
        
        checkpoint_data = CheckpointData(
            metadata=CheckpointMetadata(
                version="1.0",
                created_at=datetime.utcnow().isoformat() + "Z",
                input_file=str(self._input_path),
                input_file_hash=self._calculate_file_hash(self._input_path),
                output_file=str(self._output_path),
                total_chunks=len(chunks),
                completed_chunks=chunk_index + 1,
                checkpoint_interval=self._settings.checkpoint_interval,
                settings_hash=self._calculate_settings_hash()
            ),
            translation_state={
                "last_processed_chunk_index": chunk_index,
                "translations": translations,
                "failed_chunks": [],  # TODO: Track failed chunks
                "skipped_chunks": self._identify_skipped_chunks(chunks),
                "rate_limit_stats": rate_limit_stats or {}
            },
            document_state={
                "chunks_manifest": self._serialize_chunks(chunks),
                "document_metadata": document_metadata or {}
            }
        )
        
        # Calculate integrity checksum
        checkpoint_data.integrity = {
            "checksum": self._calculate_checkpoint_hash(checkpoint_data),
            "chunk_count_verification": len(translations)
        }
        
        # Write checkpoint file
        checkpoint_file = self._generate_checkpoint_filename(chunk_index)
        self._write_checkpoint_file(checkpoint_file, checkpoint_data)
        
        # Update checkpoint manifest
        self._update_checkpoint_manifest(checkpoint_file)
        
        # Cleanup old checkpoints
        self._cleanup_old_checkpoints()
        
        self._logger.info("Checkpoint saved at chunk %d: %s", chunk_index, checkpoint_file)
        return checkpoint_file
        
    def load_latest_checkpoint(self) -> Optional[CheckpointData]:
        """Load the most recent valid checkpoint."""
        manifest = self._load_checkpoint_manifest()
        if not manifest or not manifest.get("checkpoints"):
            return None
            
        # Try checkpoints in reverse chronological order
        for checkpoint_info in reversed(manifest["checkpoints"]):
            try:
                checkpoint_file = self._checkpoint_dir / checkpoint_info["filename"]
                checkpoint_data = self._load_checkpoint_file(checkpoint_file)
                
                if self._validate_checkpoint(checkpoint_data):
                    return checkpoint_data
                else:
                    self._logger.warning("Invalid checkpoint: %s", checkpoint_file)
            except Exception as e:
                self._logger.warning("Failed to load checkpoint %s: %s", 
                                   checkpoint_info["filename"], e)
                
        return None
        
    def _validate_checkpoint(self, checkpoint: CheckpointData) -> bool:
        """Validate checkpoint integrity and compatibility."""
        
        # 1. Verify file hash matches current input
        current_hash = self._calculate_file_hash(self._input_path)
        if checkpoint.metadata.input_file_hash != current_hash:
            self._logger.error("Input file has changed since checkpoint was created")
            return False
            
        # 2. Verify checkpoint data integrity
        calculated_hash = self._calculate_checkpoint_hash(checkpoint)
        if checkpoint.integrity.get("checksum") != calculated_hash:
            self._logger.error("Checkpoint data integrity check failed")
            return False
            
        # 3. Verify chunk count consistency
        expected_chunks = checkpoint.integrity.get("chunk_count_verification", 0)
        actual_chunks = len(checkpoint.translation_state["translations"])
        if expected_chunks != actual_chunks:
            self._logger.error("Chunk count mismatch in checkpoint")
            return False
            
        # 4. Check settings compatibility (warn but don't fail)
        current_settings_hash = self._calculate_settings_hash()
        if checkpoint.metadata.settings_hash != current_settings_hash:
            self._logger.warning("Settings have changed since checkpoint - results may vary")
            
        return True
```

### 2. Resume Detection Logic

```python
# src/pipeline/checkpoint_detector.py

class CheckpointDetector:
    """Detects and validates available checkpoints for resume operations."""
    
    def detect_resume_opportunity(self, input_path: Path) -> Optional[ResumeState]:
        """Check for valid checkpoints that can be resumed."""
        
        checkpoint_manager = CheckpointManager(input_path)
        latest_checkpoint = checkpoint_manager.load_latest_checkpoint()
        
        if not latest_checkpoint:
            return None
            
        return ResumeState(
            checkpoint_file=checkpoint_manager.get_latest_checkpoint_path(),
            input_file=Path(latest_checkpoint.metadata.input_file),
            completed_chunks=latest_checkpoint.metadata.completed_chunks,
            total_chunks=latest_checkpoint.metadata.total_chunks,
            progress_percentage=self._calculate_progress(latest_checkpoint),
            estimated_time_saved=self._estimate_time_saved(latest_checkpoint),
            created_at=latest_checkpoint.metadata.created_at
        )
    
    def prompt_user_resume(self, resume_state: ResumeState) -> bool:
        """Interactive prompt for resume decision."""
        
        print(f"\n🔄 Checkpoint Found!")
        print(f"   Progress: {resume_state.completed_chunks:,}/{resume_state.total_chunks:,} chunks ({resume_state.progress_percentage:.1f}%)")
        print(f"   Created:  {resume_state.created_at}")
        print(f"   Time Saved: ~{resume_state.estimated_time_saved}")
        
        while True:
            response = input("\nResume from checkpoint? (y/n): ").lower().strip()
            if response in ['y', 'yes']:
                return True
            elif response in ['n', 'no']:
                return False
            print("Please enter 'y' for yes or 'n' for no.")
```

### 3. Incremental Document Writing Strategy

```python
# src/translation/translation_cache.py

class TranslationCache:
    """Thread-safe cache for translation results with checkpoint integration."""
    
    def __init__(self, checkpoint_manager: Optional[CheckpointManager] = None):
        self._translations: Dict[str, str] = {}
        self._lock = threading.RLock()
        self._checkpoint_manager = checkpoint_manager
        self._pending_writes = 0
        
    def store_translation(self, chunk_id: str, translation: str) -> None:
        """Store a completed translation and trigger checkpoint if needed."""
        with self._lock:
            self._translations[chunk_id] = translation
            
            # Check if checkpoint interval reached
            if (self._checkpoint_manager and 
                len(self._translations) % self._checkpoint_manager.interval == 0):
                
                # Trigger checkpoint save (non-blocking)
                self._schedule_checkpoint_save()
                
    def restore_from_checkpoint(self, checkpoint: CheckpointData) -> int:
        """Restore translation state from checkpoint data."""
        with self._lock:
            self._translations = checkpoint.translation_state["translations"].copy()
            return checkpoint.translation_state["last_processed_chunk_index"]
            
    def get_all_translations(self) -> Dict[str, str]:
        """Get copy of all cached translations."""
        with self._lock:
            return self._translations.copy()
```

### 4. Error Recovery Mechanisms

```python
# Corruption Detection & Recovery Strategy

class CheckpointRecovery:
    """Advanced checkpoint recovery and validation systems."""
    
    def recover_from_corruption(self, 
                               corrupted_file: Path,
                               checkpoint_manager: CheckpointManager) -> Optional[CheckpointData]:
        """Implement multi-level recovery strategy for corrupted checkpoints."""
        
        self._logger.warning("Corrupted checkpoint detected: %s", corrupted_file)
        
        # Strategy 1: Try previous checkpoint
        previous_checkpoint = checkpoint_manager.get_previous_checkpoint(corrupted_file)
        if previous_checkpoint and checkpoint_manager.validate_checkpoint(previous_checkpoint):
            self._logger.info("Recovered using previous checkpoint")
            return previous_checkpoint
            
        # Strategy 2: Partial recovery from corrupted data  
        partial_data = self._attempt_partial_recovery(corrupted_file)
        if partial_data:
            self._logger.info("Partial recovery successful")
            return partial_data
            
        # Strategy 3: Fall back to starting from scratch
        self._logger.error("All recovery attempts failed - will restart translation")
        return None
        
    def _attempt_partial_recovery(self, corrupted_file: Path) -> Optional[CheckpointData]:
        """Attempt to extract usable translations from corrupted checkpoint."""
        try:
            with open(corrupted_file, 'r', encoding='utf-8') as f:
                content = f.read()
                
            # Try to parse JSON with error recovery
            import json
            decoder = json.JSONDecoder()
            
            # Attempt to find valid JSON segments
            translations = {}
            
            # Look for translation data patterns
            import re
            translation_pattern = r'"([^"]+)":\s*"([^"]*(?:\\.[^"]*)*)"'
            matches = re.findall(translation_pattern, content)
            
            for chunk_id, translation in matches:
                if chunk_id.startswith(('body.', 'section[')):  # Valid chunk IDs
                    translations[chunk_id] = translation.replace('\\"', '"')
                    
            if translations:
                # Create minimal checkpoint with recovered data
                return self._create_recovery_checkpoint(translations)
                
        except Exception as e:
            self._logger.error("Partial recovery failed: %s", e)
            
        return None
```

### 5. Testing Strategy

```python
# tests/test_checkpoint_system.py

class TestCheckpointSystem:
    """Comprehensive test suite for checkpoint functionality."""
    
    def test_checkpoint_creation_and_validation(self):
        """Test basic checkpoint save/load cycle."""
        pass
        
    def test_resume_from_checkpoint(self):
        """Test complete resume workflow."""
        pass
        
    def test_corruption_recovery(self):
        """Test recovery from corrupted checkpoint files."""
        pass
        
    def test_concurrent_checkpoint_access(self):
        """Test thread safety of checkpoint operations.""" 
        pass
        
    def test_file_change_detection(self):
        """Test detection of input file modifications."""
        pass
        
    def test_settings_compatibility_check(self):
        """Test handling of settings changes between sessions."""
        pass
        
    @pytest.fixture
    def mock_translation_pipeline(self):
        """Create mock pipeline for testing."""
        pass
        
    @pytest.fixture
    def sample_checkpoint_data(self):
        """Generate sample checkpoint data for tests."""
        pass
```

## Implementation Timeline

**Total Estimated Duration**: 12-18 days

### Week 1
- **Days 1-3**: Phase 1 - Core Infrastructure
- **Days 4-5**: Phase 2 - Translation Cache System

### Week 2  
- **Days 1-3**: Phase 3 - Resume Detection & Recovery
- **Days 4-5**: Phase 4 - CLI Integration

### Week 3
- **Days 1-3**: Phase 5 - Advanced Error Handling  
- **Days 4-5**: Phase 6 - Testing & Documentation

## Risk Mitigation

### Technical Risks
1. **Checkpoint File Size**: Large documents may create large checkpoint files
   - **Mitigation**: Implement compression and chunk-based storage

2. **Memory Usage**: Caching all translations in memory
   - **Mitigation**: Implement periodic cache flushes and memory monitoring

3. **Concurrency Issues**: Multiple processes accessing checkpoints
   - **Mitigation**: File locking and atomic write operations

### User Experience Risks  
1. **Complex Resume Workflow**: Users may find resume prompts confusing
   - **Mitigation**: Clear messaging and sensible defaults

2. **Checkpoint Cleanup**: Old checkpoints consuming disk space
   - **Mitigation**: Automatic cleanup with configurable retention policies

This implementation guide provides the foundation for building a robust, production-ready checkpoint system that seamlessly integrates with the existing translation pipeline while providing reliable progress preservation and recovery capabilities.