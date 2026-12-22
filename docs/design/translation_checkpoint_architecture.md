# Translation Pipeline Checkpoint/Resume Architecture

## Overview
This document outlines the architectural design for implementing a robust checkpoint/resume system in the translation pipeline to prevent progress loss during failures.

## Problem Statement
The current pipeline fails completely when errors occur during chunk translation (e.g., at chunk 4243/7628), forcing users to restart from the beginning and lose significant progress and costs.

## Design Requirements
- **Checkpoint Frequency**: Every 25 chunks
- **Storage Location**: `.checkpoints/` subdirectory relative to input file
- **Resume Behavior**: Auto-detect with user prompt
- **Document Handling**: Separate translation cache + final assembly
- **Error Recovery**: Basic corruption detection and fallback

## Architecture Components

### 1. Checkpoint Data Structure

```json
{
  "metadata": {
    "version": "1.0",
    "created_at": "2025-01-26T01:45:00Z",
    "input_file": "document.docx",
    "input_file_hash": "sha256:abc123...",
    "output_file": "document_translated.docx",
    "total_chunks": 7628,
    "completed_chunks": 4243,
    "checkpoint_interval": 25,
    "settings_hash": "sha256:def456..."
  },
  "translation_state": {
    "last_processed_chunk_index": 4242,
    "translations": {
      "body.paragraph[0]": "ਅਨੁਵਾਦਿਤ ਟੈਕਸਟ...",
      "body.paragraph[1]": "ਹੋਰ ਅਨੁਵਾਦਿਤ ਟੈਕਸਟ...",
      "...": "..."
    },
    "failed_chunks": [],
    "skipped_chunks": ["body.image[5]", "body.metadata[2]"],
    "rate_limit_stats": {
      "tokens_used": 125000,
      "requests_made": 4200,
      "last_request_time": "2025-01-26T01:44:58Z"
    }
  },
  "document_state": {
    "chunks_manifest": {
      "chunks": [...],
      "parents": {...},
      "children": {...}
    },
    "document_metadata": {...}
  },
  "integrity": {
    "checksum": "sha256:checksum_of_translation_data",
    "chunk_count_verification": 4243
  }
}
```

### 2. Checkpoint Storage Format

**File Naming Convention:**
```
.checkpoints/{input_filename}_checkpoint_{timestamp}_{chunk_index}.json
```

**Example:**
```
.checkpoints/document_checkpoint_20250126T014500Z_4225.json
.checkpoints/document_checkpoint_20250126T014500Z_4250.json  # Latest
```

**Directory Structure:**
```
project_dir/
├── document.docx                    # Input file
├── document_translated.docx         # Output file (when complete)
└── .checkpoints/
    ├── document_checkpoint_20250126T014500Z_4225.json
    ├── document_checkpoint_20250126T014500Z_4250.json
    └── .checkpoint_manifest.json    # Index of available checkpoints
```

### 3. System Architecture Diagram

```mermaid
graph TB
    subgraph "Translation Pipeline Flow"
        A[Start Translation] --> B[Load Document]
        B --> C[Extract Chunks]
        C --> D[Check for Existing Checkpoints]
        D --> E{Resume from Checkpoint?}
        E -->|Yes| F[Load Checkpoint State]
        E -->|No| G[Start Fresh Translation]
        F --> H[Resume from Chunk N]
        G --> H
        H --> I[Translate Chunk]
        I --> J{Chunk Complete?}
        J -->|Success| K[Store Translation]
        J -->|Failure| L[Handle Retry Logic]
        L --> I
        K --> M{Checkpoint Interval?}
        M -->|Yes| N[Save Checkpoint]
        M -->|No| O{More Chunks?}
        N --> O
        O -->|Yes| H
        O -->|No| P[Apply All Translations]
        P --> Q[Save Final Document]
        Q --> R[Cleanup Checkpoints]
        R --> S[Complete]
    end

    subgraph "Checkpoint Management"
        N --> T[CheckpointManager]
        T --> U[Serialize Translation State]
        U --> V[Calculate Integrity Checksum]
        V --> W[Write Checkpoint File]
        W --> X[Update Manifest]
    end

    subgraph "Resume Logic"
        D --> Y[CheckpointDetector]
        Y --> Z[Scan .checkpoints Directory]
        Z --> AA[Validate Checkpoint Files]
        AA --> BB[Present Resume Options]
        BB --> E
    end
```

### 4. Integration Points

#### 4.1 Modified TranslationPipeline.run()
```python
def run(self, input_path: Path, output_path: Optional[Path] = None, 
        glossary: Optional[Mapping[str, str]] = None) -> Path:
    
    # 1. Checkpoint detection and resume logic
    checkpoint_manager = CheckpointManager(input_path, output_path)
    resume_state = checkpoint_manager.detect_resume_opportunity()
    
    if resume_state:
        user_choice = self._prompt_user_resume(resume_state)
        if user_choice:
            return self._resume_from_checkpoint(resume_state, glossary)
    
    # 2. Continue with normal flow but with checkpoint integration
    return self._run_with_checkpoints(input_path, output_path, glossary)
```

#### 4.2 Enhanced ChunkTranslationService
```python
class ChunkTranslationService:
    def __init__(self, chunker: DocxChunker, translator: GptTranslator, 
                 checkpoint_manager: Optional[CheckpointManager] = None):
        self._checkpoint_manager = checkpoint_manager
        self._translation_cache: Dict[str, str] = {}
        
    def translate_document_with_checkpoints(
        self, document: DocxDocument, glossary: Optional[Mapping[str, str]] = None,
        resume_from_chunk: int = 0
    ) -> Dict[str, str]:
        chunks = self._chunker.extract_chunks(document)
        
        # Resume logic
        start_index = resume_from_chunk
        if self._checkpoint_manager and resume_from_chunk > 0:
            self._translation_cache = self._checkpoint_manager.load_translations()
            
        for index, chunk in enumerate(chunks[start_index:], start=start_index):
            # Translate chunk
            translation_result, _ = self._translator.translate_chunk_with_retry(chunk, glossary)
            if translation_result:
                self._translation_cache[chunk.id] = translation_result.translation
                
            # Checkpoint every N chunks
            if (index + 1) % self._checkpoint_manager.interval == 0:
                self._checkpoint_manager.save_checkpoint(
                    chunk_index=index,
                    translations=self._translation_cache,
                    chunks=chunks,
                    document_metadata=self._get_document_metadata(document)
                )
                
        return self._translation_cache
```

### 5. New Components to Implement

#### 5.1 CheckpointManager
- **Location**: `src/pipeline/checkpoint_manager.py`
- **Responsibilities**: 
  - Checkpoint file I/O operations
  - Integrity validation
  - Cleanup management
  - Configuration handling

#### 5.2 CheckpointDetector  
- **Location**: `src/pipeline/checkpoint_detector.py`
- **Responsibilities**:
  - Scan for existing checkpoints
  - Validate checkpoint compatibility
  - Present resume options to user

#### 5.3 TranslationCache
- **Location**: `src/translation/translation_cache.py` 
- **Responsibilities**:
  - In-memory translation storage
  - Serialization/deserialization
  - Merge operations for resume scenarios

#### 5.4 CheckpointSettings
- **Integration**: Add to `src/config/settings.py`
- **New Settings**:
```python
# Checkpoint configuration
enable_checkpoints: bool = Field(default=True, env="ENABLE_CHECKPOINTS")
checkpoint_interval: int = Field(default=25, env="CHECKPOINT_INTERVAL")
checkpoint_directory: str = Field(default=".checkpoints", env="CHECKPOINT_DIR")
auto_resume: bool = Field(default=False, env="AUTO_RESUME")
max_checkpoint_files: int = Field(default=10, env="MAX_CHECKPOINT_FILES")
checkpoint_compression: bool = Field(default=True, env="CHECKPOINT_COMPRESSION")
```

### 6. Error Recovery Strategy

#### 6.1 Checkpoint Corruption Detection
- **Integrity Checksums**: Validate checkpoint data integrity using SHA-256 hashes
- **Structural Validation**: Verify JSON schema and required fields
- **Fallback Logic**: Automatically fall back to previous valid checkpoint

#### 6.2 Recovery Scenarios
1. **Corrupted Latest Checkpoint**: Fall back to previous checkpoint
2. **Missing Translation Data**: Re-translate missing chunks only  
3. **Document Mismatch**: Detect input file changes and invalidate checkpoints
4. **Settings Changes**: Detect incompatible settings and warn user

### 7. User Interface Design

#### 7.1 CLI Integration
```bash
# Automatic detection
python -m src.cli --input document.docx --output translated.docx
# Output: "Found checkpoint at chunk 4250. Resume translation? (y/n)"

# Explicit resume
python -m src.cli --input document.docx --resume

# Explicit checkpoint file
python -m src.cli --input document.docx --checkpoint .checkpoints/document_checkpoint_xyz.json

# Disable checkpoints
python -m src.cli --input document.docx --no-checkpoints
```

#### 7.2 Progress Reporting
```
Translation Progress: [████████████████████████████████████████] 4250/7628 (55.7%)
Checkpoint saved at chunk 4250
Estimated time remaining: 2h 15m
```

This design provides a robust, user-friendly checkpoint system that integrates seamlessly with the existing pipeline while addressing all the critical requirements for progress preservation and recovery.