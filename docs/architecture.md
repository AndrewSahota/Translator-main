
# Translator Program - Architecture Overview

## Table of Contents

1. [System Overview](#system-overview)
2. [Core Architectural Layers](#core-architectural-layers)
3. [Data Flow Patterns](#data-flow-patterns)
4. [Component Interactions](#component-interactions)
5. [Design Patterns](#design-patterns)
6. [Scalability and Performance Architecture](#scalability-and-performance-architecture)
7. [Configuration Management](#configuration-management)
8. [Error Handling and Recovery](#error-handling-and-recovery)

## System Overview

The Translator program is a comprehensive DOCX translation system built with a layered architecture designed for **scalability**, **resilience**, and **memory efficiency**. The system translates DOCX documents using GPT-based translation services while preserving complex document formatting and structure.

### High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                          CLI Layer                              │
│                      User Interface                             │
└─────────────────────────┬───────────────────────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────────┐
│                     Pipeline Layer                             │
│                 Orchestration & Workflow                       │
└─────────────────────────┬───────────────────────────────────────┘
                          │
    ┌─────────────────────▼─────────────────────┐
    │              Translation Layer            │
    │          Services & Rate Limiting         │
    └─────────────────────┬─────────────────────┘
                          │
    ┌─────────────────────▼─────────────────────┐
    │               Chunking Layer              │
    │         Document Processing               │
    └─────────────────────┬─────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────────┐
│                        I/O Layer                               │
│          Document Loading, Streaming & Writing                 │
└─────────────────────────┬───────────────────────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────────┐
│                  Configuration Layer                           │
│              Settings & Environment Management                  │
└─────────────────────────────────────────────────────────────────┘

        ┌─────────────────────────────────────────┐
        │             Utils Layer                 │
        │         Logging & Utilities             │
        └─────────────────────────────────────────┘
```

### Core Architectural Principles

1. **Layered Architecture**: Clear separation of concerns across distinct layers
2. **Memory Streaming**: Handle large documents without memory exhaustion
3. **Rate Limiting**: Multi-tier protection against API throttling
4. **Circuit Breaker Pattern**: Resilience against upstream service failures
5. **Configuration-Driven**: Flexible behavior through environment settings
6. **Error Recovery**: Graceful degradation and resume capabilities

## Core Architectural Layers

### 1. CLI Layer
**Location**: [`src/cli.py`](../src/cli.py)

**Responsibility**: User interface and command processing

**Key Components**:
- **Argument Parsing**: Validates input files, output paths, and glossaries
- **Logging Configuration**: Sets up structured logging across the system
- **Pipeline Factory**: Creates configured translation pipeline instances

**Design Decisions**:
- Input validation at the CLI boundary prevents invalid data from propagating
- Supports optional glossary files for translation customization
- Configurable log levels for development and production use

### 2. Pipeline Layer
**Location**: [`src/pipeline/orchestrator.py`](../src/pipeline/orchestrator.py)

**Responsibility**: Orchestration and workflow management

**Key Components**:
- **TranslationPipeline**: Main orchestrator coordinating the end-to-end translation workflow
- **Error Handling**: Comprehensive exception handling with detailed error context
- **Progress Tracking**: Structured logging of pipeline stages

**Workflow Stages**:
1. Document loading via DocxLoader
2. Chunk extraction via DocxChunker  
3. Translation via ChunkTranslationService
4. Translation application via DocxRewriter
5. Document persistence via DocxPersistence

### 3. Translation Layer
**Location**: [`src/translation/`](../src/translation/)

**Responsibility**: Translation services and rate limiting

#### Core Components

**GptTranslator** ([`src/translation/translator.py`](../src/translation/translator.py:59-299)):
- GPT-powered translation with comprehensive retry logic
- Rate-limited API requests with token estimation
- Circuit breaker integration for service resilience
- Structured error handling for different failure modes

**ChunkTranslationService** ([`src/translation/translator.py`](../src/translation/translator.py:301-350)):
- High-level service orchestrating chunk extraction and translation
- Coordinates between DocxChunker and GptTranslator
- Filters non-translatable content to optimize API usage

**RateLimitManager** ([`src/translation/rate_limiter.py`](../src/translation/rate_limiter.py:344-519)):
- Multi-tier rate limiting with token bucket algorithm
- Priority-based request queuing with backpressure handling
- Circuit breaker pattern for API failure protection

### 4. Chunking Layer
**Location**: [`src/chunking/docx_chunker.py`](../src/chunking/docx_chunker.py)

**Responsibility**: Document processing and segmentation

**Key Features**:
- **Structured Element Extraction**: Converts DOCX documents into logical chunks
- **Smart Text Segmentation**: Splits large paragraphs at sentence boundaries
- **Hierarchical Relationships**: Maintains parent-child relationships between chunks
- **Streaming Support**: Can yield chunks incrementally for memory efficiency

**Chunk Types**:
- Paragraphs, tables, headers, footers
- List items, code blocks, images
- Metadata containers for complex structures

### 5. I/O Layer
**Location**: [`src/io/`](../src/io/)

**Responsibility**: Document loading, streaming, and writing

#### Core Components

**DocxLoader** ([`src/io/docx_loader.py`](../src/io/docx_loader.py)):
- Standard document loading with structured element extraction
- Automatic selection between streaming, robust, and standard loading
- Comprehensive metadata extraction and document analysis

**StreamingDocxLoader** ([`src/io/streaming_docx_loader.py`](../src/io/streaming_docx_loader.py)):
- Memory-efficient loading for large documents
- Segment-based processing with automatic cleanup
- Memory monitoring and backpressure management

**DocxRewriter** ([`src/io/docx_writer.py`](../src/io/docx_writer.py)):
- Applies translations back to DOCX documents
- Integrates with SafeDocxRewriter for formatting preservation
- Supports both batch and streaming translation application

### 6. Configuration Layer
**Location**: [`src/config/settings.py`](../src/config/settings.py)

**Responsibility**: Settings and environment management

**Configuration Categories**:
- **Translation Settings**: API keys, model parameters, retry configuration
- **Memory Streaming**: Memory limits, chunk sizes, cleanup policies
- **Rate Limiting**: Token/request limits, circuit breaker thresholds
- **Document Processing**: Parsing strategies, tolerance levels, fallback options

## Data Flow Patterns

### Standard Translation Pipeline Flow

```
Input DOCX File
       │
       ▼
┌─────────────────┐
│   DocxLoader    │ ──┐
│  load_document  │   │
└─────────┬───────┘   │
          │           │ Structured Elements
          ▼           │ + Metadata
┌─────────────────┐   │
│   DocxChunker   │ ◄─┘
│ extract_chunks  │
└─────────┬───────┘
          │ Logical Chunks
          ▼
┌─────────────────┐
│ ChunkTranslation│
│    Service      │
└─────────┬───────┘
          │ Chunk + Translation Map
          ▼
┌─────────────────┐
│  GptTranslator  │ ──┐
│ translate_chunks│   │ Rate Limited
└─────────┬───────┘   │ API Requests
          │           │
          ▼           │
┌─────────────────┐   │
│ RateLimitManager│ ◄─┘
│ Token Bucket +  │
│ Circuit Breaker │
└─────────┬───────┘
          │ Translated Text Map
          ▼
┌─────────────────┐
│   DocxRewriter  │
│apply_translations│
└─────────┬───────┘
          │ Modified Document
          ▼
┌─────────────────┐
│ DocxPersistence │
│  save_document  │
└─────────┬───────┘
          │
          ▼
    Output DOCX File
```

### Streaming Pipeline Flow for Large Documents

```
Large DOCX Input
       │
       ▼
┌─────────────────┐
│StreamingDocxLoader│
│  Memory Monitor  │
└─────────┬───────┘
          │ Document Segments
          ▼
    ┌──────────────────┐
    │ DocumentStream   │ ──┐
    │   Iterator       │   │ Memory-Aware
    └─────────┬────────┘   │ Segment Loading
              │            │
              ▼            │
    ┌──────────────────┐   │
    │ Segment Process  │ ◄─┘
    │   (Chunking)     │
    └─────────┬────────┘
              │ Incremental Chunks
              ▼
    ┌──────────────────┐
    │   Translation    │ ──┐
    │   (Per Segment)  │   │ Rate Limited
    └─────────┬────────┘   │ Translation
              │            │
              ▼            │
    ┌──────────────────┐   │
    │  Rewriter Apply  │ ◄─┘
    │  (Immediate)     │
    └─────────┬────────┘
              │
              ▼
         Auto Cleanup
              │
              ▼
    ┌──────────────────┐
    │  Final Document  │
    │   Persistence    │
    └──────────────────┘
```

### Rate Limiting and Circuit Breaker Flow

```
Translation Request
        │
        ▼
┌─────────────────┐
│ Circuit Breaker │ ──┐ OPEN? ──┐
│   Check State   │   │         │
└─────────┬───────┘   │         │
          │ CLOSED    │         │
          ▼           │         ▼
┌─────────────────┐   │   ┌──────────┐
│  Token Bucket   │   │   │  Reject  │
│   Available?    │   │   │ Request  │
└─────────┬───────┘   │   └──────────┘
          │ Yes       │         ▲
          ▼           │         │
┌─────────────────┐   │         │
│  Consume Tokens │   │ Failure │ 
│   Make Request  │   │ Count   │
└─────────┬───────┘   │ Check   │
          │           │         │
    ┌─────▼─────┐     │         │
    │ Success?  │ ────┘─────────┘
    └───────────┘
          │ Success
          ▼
    Record Success
    Reset Counters
```

## Component Interactions

### Pipeline Orchestration Patterns

The [`TranslationPipeline.run()`](../src/pipeline/orchestrator.py:55-134) method demonstrates the **Template Method Pattern**, defining the algorithm structure while allowing components to implement specific steps:

1. **Document Loading**: [`DocxLoader`](../src/io/docx_loader.py:39-181) handles file loading with automatic strategy selection
2. **Chunk Extraction**: [`DocxChunker`](../src/chunking/docx_chunker.py:136-822) converts documents to processable chunks  
3. **Translation**: [`ChunkTranslationService`](../src/translation/translator.py:301-350) coordinates translation workflow
4. **Application**: [`DocxRewriter`](../src/io/docx_writer.py:53-191) applies translations back to document
5. **Persistence**: [`DocxPersistence`](../src/io/docx_writer.py:18-51) saves the final document

### Error Propagation Mechanisms

```
Component Error Handling Hierarchy:

CLI Layer (src/cli.py:160-165)
    │ Catches all exceptions
    │ Logs errors with context
    │ Graceful application termination
    │
Pipeline Layer (src/pipeline/orchestrator.py:75-133)
    │ Wraps operations in try-catch blocks
    │ Converts exceptions to RuntimeError with context
    │ Maintains error context through the stack
    │
Service Layer (src/translation/translator.py:135-168)
    │ Implements retry logic with exponential backoff
    │ Distinguishes transient vs permanent failures
    │ Integrates with circuit breaker for failure tracking
    │
I/O Layer (src/io/docx_loader.py:596-654)
    │ Robust error handling for malformed documents
    │ Fallback strategies for unsupported structures
    │ Progressive degradation when possible
```

### Configuration Management Flow

The [`TranslationSettings`](../src/config/settings.py:14-95) class uses **Pydantic** for configuration management:

- **Environment Integration**: Automatic binding to environment variables
- **Type Validation**: Runtime validation of configuration values
- **Default Values**: Sensible defaults for development and testing
- **Factory Pattern**: [`build_translation_pipeline()`](../src/config/settings.py:73-95) constructs configured instances

## Design Patterns

### 1. Strategy Pattern
**Implementation**: Chunking and Loading Strategies

- **DocxLoader**: Automatically selects between streaming, robust, or standard loading based on file size and settings
- **DocxChunker**: Different text segmentation strategies (sentence boundary, hard split, none)
- **Rate Limiting**: Token bucket vs request-based limiting strategies

### 2. Circuit Breaker Pattern  
**Implementation**: [`CircuitBreaker`](../src/translation/rate_limiter.py:182-243)

States and transitions:
- **CLOSED**: Normal operation, requests pass through
- **OPEN**: Failures detected, requests rejected immediately  
- **HALF_OPEN**: Testing recovery, limited requests allowed

### 3. Template Method Pattern
**Implementation**: Pipeline execution in [`TranslationPipeline.run()`](../src/pipeline/orchestrator.py:55-134)

Defines the skeleton of the translation algorithm:
1. Load document
2. Extract chunks  
3. Translate chunks
4. Apply translations
5. Save document

### 4. Observer Pattern
**Implementation**: Logging and monitoring integration

- **Structured Logging**: [`get_logger()`](../src/utils/logging.py:8-24) provides consistent logging across components
- **Rate Limit Statistics**: [`RateLimitStats`](../src/translation/rate_limiter.py:44-53) for monitoring rate limiter health
- **Memory Monitoring**: [`MemoryMonitoringService`](../src/io/streaming_errors.py) tracks memory usage patterns

### 5. Factory Pattern
**Implementation**: Component construction

- **Pipeline Factory**: [`build_translation_pipeline()`](../src/config/settings.py:73-95) 
- **Loader Factory**: Dynamic loader selection based on document characteristics
- **Error Handler Factory**: Context-specific error handling strategies

## Scalability and Performance Architecture

### Memory Streaming Architecture

**Problem**: Large DOCX files can exceed available memory during processing.

**Solution**: Segment-based streaming with memory monitoring

**Key Components**:
- **DocumentStream** ([`src/io/streaming_docx_loader.py`](../src/io/streaming_docx_loader.py:130-325)): Iterator over document segments
- **MemoryMonitoringService**: Tracks memory usage and enforces limits
- **Automatic Cleanup**: Unloads processed segments to free memory

```
Memory Usage Pattern:

Peak Memory = Base Memory + (Active Segments × Avg Segment Size)

Configuration Controls:
- chunk_size_mb: Size of each document segment  
- prefetch_segments: Number of segments to keep loaded
- max_memory_mb: Hard limit triggering cleanup
- auto_cleanup: Enable automatic segment unloading
```

### Rate Limiting Architecture

**Problem**: OpenAI API has strict rate limits (tokens/minute, requests/minute).

**Solution**: Multi-tier rate limiting with intelligent queuing

**Architecture**: [`RateLimitManager`](../src/translation/rate_limiter.py:344-519)

```
Rate Limiting Tiers:

1. Token Bucket Limiter
   ├── Token Bucket: 40,000 tokens/minute capacity
   ├── Request Bucket: 500 requests/minute capacity  
   └── Automatic Refill: Continuous replenishment

2. Priority Request Queue  
   ├── Bounded Queue: Prevents memory exhaustion
   ├── Priority Ordering: CRITICAL > HIGH > NORMAL > LOW
   └── Backpressure: Drops low priority requests when full

3. Circuit Breaker
   ├── Failure Tracking: Monitors consecutive failures
   ├── State Management: CLOSED → OPEN → HALF_OPEN
   └── Recovery Testing: Gradual request resumption
```

### Asynchronous Processing Capabilities

**Current State**: Synchronous processing with plans for async enhancement

**Planned Architecture** (from [`translation_pipeline_enhancements.md`](../docs/design/translation_pipeline_enhancements.md)):

- **Worker Pool**: 4 concurrent translation workers
- **Bounded Queues**: Prevent unbounded memory growth  
- **Result Ordering**: Maintain deterministic output despite concurrent processing
- **Shared Rate Limiter**: Coordinate resource usage across workers

## Configuration Management

### Environment-Driven Configuration

The [`TranslationSettings`](../src/config/settings.py:14-95) class provides comprehensive configuration management:

**Translation Configuration**:
```python
openai_api_key: Optional[str]           # API authentication
gpt5_model: str = "gpt-5.0-translation" # Model selection  
translation_temperature: float = 0.2    # Generation randomness
max_retries: int = 3                    # Failure retry limit
```

**Memory Streaming Configuration**:
```python
enable_streaming: bool = True           # Enable streaming for large files
chunk_size_mb: int = 10                # Segment size
max_memory_mb: int = 500               # Memory limit
stream_threshold_mb: float = 50.0      # File size threshold for streaming
```

**Rate Limiting Configuration**:
```python
tokens_per_minute: int = 40000         # Token rate limit
requests_per_minute: int = 500         # Request rate limit  
circuit_breaker_enabled: bool = True   # Enable circuit breaker
circuit_breaker_failure_threshold: int = 10  # Failure threshold
```

### Configuration Validation

- **Type Safety**: Pydantic provides runtime type validation
- **Environment Binding**: Automatic mapping from environment variables
- **Default Values**: Production-ready defaults with development overrides

## Error Handling and Recovery

### Comprehensive Error Classification

The system implements sophisticated error handling with multiple error types:

**Translation Errors** ([`src/translation/translator.py`](../src/translation/translator.py:35-49)):
- `TranslationError`: Base class for translation failures
- `TransientTranslationError`: Temporary failures suitable for retry
- `NonTranslatableChunkError`: Content that shouldn't be translated

**Rate Limiting Errors** ([`src/translation/rate_limiter.py`](../src/translation/rate_limiter.py:28-41)):
- `RateLimitError`: Rate limit exceeded
- `CircuitBreakerError`: Service unavailable due to circuit breaker
- `QueueFullError`: Request queue capacity exceeded

**Streaming Errors** ([`src/io/streaming_errors.py`](../src/io/streaming_errors.py)):
- `MemoryLimitError`: Memory consumption exceeded limits
- `SegmentLoadError`: Failed to load document segment
- `DocumentCorruptionError`: Malformed DOCX structure

### Recovery Strategies

**Retry with Exponential Backoff** ([`src/translation/translator.py`](../src/translation/translator.py:118-168)):
```python
attempt = 0
backoff = self._settings.retry_backoff_seconds
while attempt < self._settings.max_retries:
    attempt += 1
    try:
        return self.translate_chunk(chunk, glossary)
    except TransientTranslationError:
        time.sleep(backoff)
        backoff = min(backoff * 2, 60)  # Exponential backoff with cap
```

**Circuit Breaker Recovery** ([`src/translation/rate_limiter.py`](../src/translation/rate_limiter.py:198-242)):
- **Open → Half-Open**: After timeout period, allow limited test requests
- **Half-Open → Closed**: Success resets failure counters  
- **Half-Open → Open**: Continued failures maintain protection

**Memory Recovery** ([`src/io/streaming_docx_loader.py`](../src/io/streaming_docx_loader.py:292-303)):
- **Automatic Cleanup**: Unload oldest segments when memory limits approached
- **Graceful Degradation**: Continue processing with reduced memory footprint
- **Resource Management**: Proper cleanup of file handles and temporary resources

### Error Context Preservation

The architecture maintains rich error context throughout the stack:

```python
# Pipeline Level - Contextual error wrapping
try:
    translations = self._translation_service.translate_document(document, glossary)
except Exception as e:
    self._logger.error("Failed to translate document: %s", e)
    raise RuntimeError(f"Failed to translate document: {e}") from e
```

This ensures that error messages provide actionable information for debugging and monitoring.

---

## Summary

The Translator program implements a sophisticated, production-ready architecture with