# API Reference Documentation

This document provides comprehensive API reference documentation for the key modules of the translator program. These modules provide the core functionality for document extraction, chunking, translation, rate limiting, streaming, and safe formatting preservation.

## Table of Contents

- [DocxChunker](#docxchunker) - Document extraction and chunking
- [GptTranslator](#gpttranslator) - Translation service with rate limiting
- [TranslationPipeline](#translationpipeline) - End-to-end orchestration
- [RateLimitManager](#ratelimitmanager) - Rate limiting system
- [StreamingDocxLoader](#streamingdocxloader) - Memory streaming functionality
- [SafeDocxWriter](#safedocxwriter) - Safe formatting preservation

---

## DocxChunker

**Source:** [`DocxChunker`](src/chunking/docx_chunker.py:137)

### Module Overview

The [`DocxChunker`](src/chunking/docx_chunker.py:137) class extracts logical text chunks from python-docx documents using structured elements. It provides intelligent paragraph splitting, table handling, and maintains document structure relationships through a comprehensive manifest system.

**Key Features:**
- Intelligent paragraph chunking with sentence boundary detection
- Table extraction with GitHub Flavored Markdown rendering
- Hierarchical chunk relationships via manifest system
- Support for headers, footers, lists, and embedded content
- Streaming-compatible chunk target generation

### Class Documentation

#### DocxChunker

**Constructor:**
```python
def __init__(self, loader: Optional[DocxLoader] = None) -> None
```

**Parameters:**
- `loader` (Optional[DocxLoader]): Custom document loader. Defaults to [`DocxLoader()`](src/io/docx_loader.py:1)

**Public Methods:**

##### [`extract_chunks()`](src/chunking/docx_chunker.py:154)

```python
def extract_chunks(
    self, document_or_result: Union[DocxDocument, DocumentLoadResult]
) -> List[Chunk]
```

Extract all chunks from a document or structured load result.

**Parameters:**
- `document_or_result` (Union[DocxDocument, DocumentLoadResult]): Source document or pre-processed result

**Returns:**
- `List[Chunk]`: List of extracted chunks

**Example:**
```python
from src.chunking.docx_chunker import DocxChunker
from docx import Document

chunker = DocxChunker()
document = Document("sample.docx")
chunks = chunker.extract_chunks(document)

for chunk in chunks:
    print(f"Chunk ID: {chunk.id}")
    print(f"Type: {chunk.chunk_type}")
    print(f"Text: {chunk.text[:100]}...")
```

##### [`chunk_document()`](src/chunking/docx_chunker.py:173)

```python
def chunk_document(
    self, document_or_result: Union[DocxDocument, DocumentLoadResult]
) -> ChunkingResult
```

Produce chunks, their manifest, and document metadata.

**Parameters:**
- `document_or_result` (Union[DocxDocument, DocumentLoadResult]): Source document

**Returns:**
- [`ChunkingResult`](src/chunking/docx_chunker.py:38): Container with chunks, manifest, and metadata

**Example:**
```python
result = chunker.chunk_document(document)
print(f"Found {len(result.chunks)} chunks")
print(f"Manifest has {len(result.manifest.parents)} parent relationships")
```

##### [`stream_chunk_targets()`](src/chunking/docx_chunker.py:216)

```python
def stream_chunk_targets(
    self,
    document: DocxDocument,
    *,
    include_non_translatable: bool = False,
) -> Iterator[ChunkTarget]
```

Yield chunk targets in document order for streaming translation workflows.

**Parameters:**
- `document` (DocxDocument): Source document
- `include_non_translatable` (bool): Whether to include non-translatable chunks

**Returns:**
- `Iterator[ChunkTarget]`: Iterator of chunk targets with paragraph references

**Example:**
```python
for target in chunker.stream_chunk_targets(document):
    print(f"Processing chunk {target.chunk.id}")
    # Apply translation to target.paragraph
```

### Usage Examples

**Basic Document Chunking:**
```python
from src.chunking.docx_chunker import DocxChunker
from docx import Document

# Initialize chunker
chunker = DocxChunker()

# Load and chunk document
document = Document("report.docx")
result = chunker.chunk_document(document)

# Process chunks
translatable_chunks = [
    chunk for chunk in result.chunks 
    if chunk.metadata.get("translatable", False)
]

print(f"Document has {len(result.chunks)} total chunks")
print(f"{len(translatable_chunks)} are translatable")
```

**Working with Chunk Manifest:**
```python
result = chunker.chunk_document(document)
manifest = result.manifest

# Find parent-child relationships
for chunk_id, parent_id in manifest.parents.items():
    if parent_id:
        print(f"Chunk {chunk_id} is child of {parent_id}")

# Find all children of a chunk
table_chunks = [c for c in result.chunks if c.chunk_type == ChunkType.TABLE]
for table_chunk in table_chunks:
    children = manifest.children.get(table_chunk.id, [])
    print(f"Table {table_chunk.id} has {len(children)} children")
```

### Integration Notes

[`DocxChunker`](src/chunking/docx_chunker.py:137) integrates with:
- [`DocxLoader`](src/io/docx_loader.py:1) for document preprocessing
- [`GptTranslator`](src/translation/translator.py:59) for translation workflows
- [`TranslationPipeline`](src/pipeline/orchestrator.py:14) for end-to-end processing
- [`StreamingDocxLoader`](src/io/streaming_docx_loader.py:327) for memory-efficient processing

---

## GptTranslator

**Source:** [`GptTranslator`](src/translation/translator.py:59)

### Module Overview

The [`GptTranslator`](src/translation/translator.py:59) class provides GPT-powered translation with comprehensive rate limiting protection. It handles translation requests with retry semantics, circuit breaker patterns, and intelligent queuing to prevent API limits from disrupting workflows.

**Key Features:**
- OpenAI GPT integration with JSON response parsing
- Multi-tier rate limiting with token bucket and circuit breaker
- Automatic retry with exponential backoff
- Request queuing with priority handling
- Translation result validation and chunk ID verification

### Class Documentation

#### GptTranslator

**Constructor:**
```python
def __init__(
    self,
    *,
    settings: Optional[TranslationSettings] = None,
    prompt_builder: Optional[PromptBuilder] = None,
    client: Optional[OpenAI] = None,
    rate_limit_manager: Optional[RateLimitManager] = None,
) -> None
```

**Parameters:**
- `settings` (Optional[TranslationSettings]): Translation configuration
- `prompt_builder` (Optional[PromptBuilder]): Custom prompt builder
- `client` (Optional[OpenAI]): Pre-configured OpenAI client
- `rate_limit_manager` (Optional[RateLimitManager]): Rate limiting manager

**Raises:**
- `ValueError`: If OpenAI API key is not provided in settings

**Public Methods:**

##### [`translate_chunks()`](src/translation/translator.py:93)

```python
def translate_chunks(
    self,
    chunks: Sequence[Chunk],
    glossary: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]
```

Translate multiple chunks, returning chunk ID to translation mapping.

**Parameters:**
- `chunks` (Sequence[Chunk]): Ordered collection of chunks to translate
- `glossary` (Optional[Mapping[str, str]]): Glossary of phrase translations

**Returns:**
- `Dict[str, str]`: Mapping of chunk IDs to translated text

**Example:**
```python
from src.translation.translator import GptTranslator
from src.config import TranslationSettings

# Configure translator
settings = TranslationSettings(
    openai_api_key="your-api-key",
    gpt5_model="gpt-4",
    max_retries=3
)
translator = GptTranslator(settings=settings)

# Translate chunks with glossary
glossary = {"Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "Thank you": "ਧੰਨਵਾਦ"}
translations = translator.translate_chunks(chunks, glossary)

for chunk_id, translation in translations.items():
    print(f"Chunk {chunk_id}: {translation}")
```

##### [`translate_chunk_with_retry()`](src/translation/translator.py:118)

```python
def translate_chunk_with_retry(
    self,
    chunk: Chunk,
    glossary: Optional[Mapping[str, str]] = None,
) -> Tuple[Optional[TranslationResult], int]
```

Translate a single chunk with retry/backoff semantics and rate limiting.

**Parameters:**
- `chunk` (Chunk): Chunk to translate
- `glossary` (Optional[Mapping[str, str]]): Glossary of phrase translations

**Returns:**
- `Tuple[Optional[TranslationResult], int]`: Translation result and attempt count

**Raises:**
- [`TranslationError`](src/translation/translator.py:35): If translation fails after all retries

##### [`is_translatable()`](src/translation/translator.py:184)

```python
def is_translatable(self, chunk: Chunk) -> bool
```

Determine if a chunk contains textual content needing translation.

**Parameters:**
- `chunk` (Chunk): Chunk to evaluate

**Returns:**
- `bool`: True if chunk should be translated

##### [`get_rate_limit_stats()`](src/translation/translator.py:287)

```python
def get_rate_limit_stats(self) -> RateLimitStats
```

Get current rate limiting statistics.

**Returns:**
- [`RateLimitStats`](src/translation/rate_limiter.py:43): Current rate limiting metrics

### Usage Examples

**Basic Translation Setup:**
```python
from src.translation.translator import GptTranslator
from src.config import TranslationSettings

# Configure translation settings
settings = TranslationSettings(
    openai_api_key="your-openai-api-key",
    gpt5_model="gpt-4",
    translation_temperature=0.1,
    max_retries=5,
    retry_backoff_seconds=2.0,
    # Rate limiting
    tokens_per_minute=90000,
    requests_per_minute=3500,
    max_queue_size=100
)

# Initialize translator
translator = GptTranslator(settings=settings)
```

**Translation with Glossary:**
```python
# Define domain-specific glossary
christian_glossary = {
    "God": "ਰੱਬ",
    "Jesus Christ": "ਯਿਸੂ ਮਸੀਹ", 
    "Holy Spirit": "ਪਵਿੱਤਰ ਆਤਮਾ",
    "salvation": "ਮੁਕਤੀ",
    "grace": "ਕਿਰਪਾ"
}

# Translate with glossary
translations = translator.translate_chunks(chunks, christian_glossary)
```

**Rate Limiting Monitoring:**
```python
# Check rate limiting status
if translator.is_rate_limiter_healthy():
    print("Rate limiter is healthy")
else:
    print("Rate limiter circuit breaker is open")

# Get statistics
stats = translator.get_rate_limit_stats()
print(f"Tokens used: {stats.tokens_used}")
print(f"Requests made: {stats.requests_made}")
print(f"Queue size: {stats.queue_size}")
print(f"Circuit breaker: {stats.circuit_breaker_state}")
```

### Exception Handling

```python
from src.translation.translator import (
    TranslationError, 
    TransientTranslationError, 
    NonTranslatableChunkError
)

try:
    result, attempts = translator.translate_chunk_with_retry(chunk)
    print(f"Translation successful after {attempts} attempts")
except NonTranslatableChunkError:
    print("Chunk is not suitable for translation")
except TransientTranslationError as e:
    print(f"Temporary error, may succeed on retry: {e}")
except TranslationError as e:
    print(f"Translation failed permanently: {e}")
    print(f"Attempts made: {e.attempts}")
```

### Integration Notes

[`GptTranslator`](src/translation/translator.py:59) integrates with:
- [`RateLimitManager`](src/translation/rate_limiter.py:344) for comprehensive rate limiting
- [`PromptBuilder`](src/translation/prompt_builder.py:1) for prompt construction
- [`TranslationPipeline`](src/pipeline/orchestrator.py:14) for orchestrated workflows
- [`ChunkTranslationService`](src/translation/translator.py:301) for high-level services

---

## TranslationPipeline

**Source:** [`TranslationPipeline`](src/pipeline/orchestrator.py:14)

### Module Overview

The [`TranslationPipeline`](src/pipeline/orchestrator.py:14) class coordinates the end-to-end DOCX translation workflow. It orchestrates document loading, chunking, translation, rewriting, and persistence operations with comprehensive error handling and logging.

**Key Features:**
- End-to-end document translation orchestration
- Configurable component injection for testing and customization
- Comprehensive error handling with detailed logging
- Automatic output path resolution
- Integration with all core translator components

### Class Documentation

#### TranslationPipeline

**Constructor:**
```python
def __init__(
    self,
    *,
    loader: Optional[DocxLoader] = None,
    chunker: Optional[DocxChunker] = None,
    translator: Optional[GptTranslator] = None,
    translation_service: Optional[ChunkTranslationService] = None,
    rewriter: Optional[DocxRewriter] = None,
    persistence: Optional[DocxPersistence] = None,
) -> None
```

**Parameters:**
- `loader` (Optional[DocxLoader]): Document loader component
- `chunker` (Optional[DocxChunker]): Document chunker component  
- `translator` (Optional[GptTranslator]): Translation component
- `translation_service` (Optional[ChunkTranslationService]): High-level translation service
- `rewriter` (Optional[DocxRewriter]): Document rewriter component
- `persistence` (Optional[DocxPersistence]): Document persistence component

**Note:** Components default to their standard implementations if not provided.

**Public Methods:**

##### [`run()`](src/pipeline/orchestrator.py:55)

```python
def run(
    self,
    input_path: Path,
    output_path: Optional[Path] = None,
    glossary: Optional[Mapping[str, str]] = None,
) -> Path
```

Execute the translation pipeline for the given document path.

**Parameters:**
- `input_path` (Path): Path to the source DOCX file
- `output_path` (Optional[Path]): Target path for translated document
- `glossary` (Optional[Mapping[str, str]]): Mapping of phrases to preferred translations

**Returns:**
- `Path`: Resolved output path where the translated document was persisted

**Raises:**
- `FileNotFoundError`: If the input file does not exist
- `RuntimeError`: If critical pipeline operations fail

### Usage Examples

**Basic Pipeline Execution:**
```python
from pathlib import Path
from src.pipeline.orchestrator import TranslationPipeline

# Initialize pipeline with defaults
pipeline = TranslationPipeline()

# Execute translation
input_file = Path("documents/report.docx")
output_file = pipeline.run(
    input_path=input_file,
    output_path=Path("documents/report_punjabi.docx")
)

print(f"Translation completed: {output_file}")
```

**Pipeline with Custom Components:**
```python
from src.chunking.docx_chunker import DocxChunker
from src.translation.translator import GptTranslator
from src.config import TranslationSettings

# Configure custom components
settings = TranslationSettings(
    openai_api_key="your-api-key",
    max_retries=5,
    tokens_per_minute=90000
)

custom_chunker = DocxChunker()
custom_translator = GptTranslator(settings=settings)

# Initialize pipeline with custom components
pipeline = TranslationPipeline(
    chunker=custom_chunker,
    translator=custom_translator
)

# Execute with glossary
glossary = {"technical term": "ਤਕਨੀਕੀ ਸ਼ਬਦ"}
result_path = pipeline.run(
    input_path=Path("technical_doc.docx"),
    glossary=glossary
)
```

**Error Handling:**
```python
from pathlib import Path
from src.pipeline.orchestrator import TranslationPipeline

pipeline = TranslationPipeline()

try:
    result = pipeline.run(Path("input.docx"))
    print(f"Success: {result}")
except FileNotFoundError as e:
    print(f"Input file not found: {e}")
except RuntimeError as e:
    print(f"Pipeline error: {e}")
    # Check logs for detailed error information
```

**Batch Processing:**
```python
from pathlib import Path
from src.pipeline.orchestrator import TranslationPipeline

pipeline = TranslationPipeline()
input_dir = Path("documents/to_translate")
output_dir = Path("documents/translated")

# Process all DOCX files
for docx_file in input_dir.glob("*.docx"):
    try:
        output_path = output_dir / f"{docx_file.stem}_translated.docx"
        result = pipeline.run(docx_file, output_path)
        print(f"Translated: {docx_file.name} -> {result.name}")
    except Exception as e:
        print(f"Failed to translate {docx_file.name}: {e}")
```

### Integration Notes

[`TranslationPipeline`](src/pipeline/orchestrator.py:14) integrates with:
- [`DocxLoader`](src/io/docx_loader.py:1) for document loading
- [`DocxChunker`](src/chunking/docx_chunker.py:137) for text extraction
- [`GptTranslator`](src/translation/translator.py:59) for translation services
- [`DocxRewriter`](src/io/docx_writer.py:1) for applying translations
- [`DocxPersistence`](src/io/docx_writer.py:1) for saving translated documents

The pipeline provides a high-level interface that abstracts the complexity of coordinating these components while maintaining flexibility for customization and testing.

---

## RateLimitManager

**Source:** [`RateLimitManager`](src/translation/rate_limiter.py:344)

### Module Overview

The [`RateLimitManager`](src/translation/rate_limiter.py:344) class provides comprehensive rate limiting for OpenAI API requests. It implements multi-tier protection including token bucket limiting, intelligent request queuing with priority handling, and circuit breaker patterns to prevent cascading failures.

**Key Features:**
- Token bucket algorithm for smooth rate limiting
- Priority-based request queuing with backpressure handling
- Circuit breaker pattern for failure protection
- Real-time statistics and health monitoring
- Thread-safe operation for concurrent access

### Class Documentation

#### RateLimitManager

**Constructor:**
```python
def __init__(self, settings: Optional[TranslationSettings] = None)
```

**Parameters:**
- `settings` (Optional[TranslationSettings]): Configuration settings for rate limiting

#### Priority

**Source:** [`Priority`](src/translation/rate_limiter.py:20)

```python
class Priority(enum.IntEnum):
    LOW = 3
    NORMAL = 2  
    HIGH = 1
    CRITICAL = 0
```

Request priority levels for intelligent queuing.

**Public Methods:**

##### [`execute_request()`](src/translation/rate_limiter.py:375)

```python
def execute_request(
    self,
    request_func: Callable[[], Any],
    token_estimate: int,
    chunk_id: str,
    priority: Priority = Priority.NORMAL,
    timeout: Optional[float] = None
) -> Any
```

Execute a request with full rate limiting protection.

**Parameters:**
- `request_func` (Callable[[], Any]): Function that makes the API request
- `token_estimate` (int): Estimated tokens for this request
- `chunk_id` (str): Unique identifier for the request
- `priority` (Priority): Request priority level
- `timeout` (Optional[float]): Maximum time to wait for execution

**Returns:**
- `Any`: The result of the request function

**Raises:**
- [`CircuitBreakerError`](src/translation/rate_limiter.py:33): If circuit breaker is open
- [`RateLimitError`](src/translation/rate_limiter.py:28): If rate limits cannot be satisfied
- [`QueueFullError`](src/translation/rate_limiter.py:38): If request queue is full

##### [`get_stats()`](src/translation/rate_limiter.py:497)

```python
def get_stats(self) -> RateLimitStats
```

Get current rate limiting statistics.

**Returns:**
- [`RateLimitStats`](src/translation/rate_limiter.py:43): Current rate limiting metrics

##### [`is_healthy()`](src/translation/rate_limiter.py:515)

```python
def is_healthy(self) -> bool
```

Check if the rate limiter is in a healthy state.

**Returns:**
- `bool`: True if rate limiter is healthy (circuit breaker not open)

##### [`clear_queue()`](src/translation/rate_limiter.py:511)

```python
def clear_queue(self) -> None
```

Clear the request queue.

### Usage Examples

**Basic Rate Limiting Setup:**
```python
from src.translation.rate_limiter import RateLimitManager, Priority
from src.config import TranslationSettings

# Configure rate limiting
settings = TranslationSettings(
    tokens_per_minute=90000,
    requests_per_minute=3500,
    max_queue_size=100,
    circuit_breaker_enabled=True,
    circuit_breaker_failure_threshold=10,
    circuit_breaker_timeout_seconds=60
)

# Initialize rate limiter
rate_limiter = RateLimitManager(settings)
```

**Executing Rate-Limited Requests:**
```python
def make_api_request():
    # Your OpenAI API call here
    response = openai_client.chat.completions.create(
        model="gpt-4",
        messages=[{"role": "user", "content": "Translate this text"}],
        temperature=0.1
    )
    return response

# Execute with rate limiting
try:
    result = rate_limiter.execute_request(
        request_func=make_api_request,
        token_estimate=150,  # Estimated tokens for this request
        chunk_id="paragraph_001",
        priority=Priority.HIGH,
        timeout=30.0
    )
    print("Request successful")
except CircuitBreakerError:
    print("Circuit breaker is open, service unavailable")
except RateLimitError as e:
    print(f"Rate limit exceeded: {e}")
except QueueFullError:
    print("Request queue is full, try again later")
```

**Monitoring Rate Limiter Health:**
```python
# Check health status
if rate_limiter.is_healthy():
    print("Rate limiter is healthy")
else:
    print("Rate limiter circuit breaker is open")

# Get detailed statistics
stats = rate_limiter.get_stats()
print(f"Tokens used: {stats.tokens_used}")
print(f"Requests made: {stats.requests_made}")
print(f"Tokens remaining: {stats.tokens_remaining}")
print(f"Requests remaining: {stats.requests_remaining}")
print(f"Queue size: {stats.queue_size}")
print(f"Circuit breaker state: {stats.circuit_breaker_state}")
```

**Priority-Based Request Handling:**
```python
from src.translation.rate_limiter import Priority

# High-priority request (processed first)
result = rate_limiter.execute_request(
    request_func=critical_translation_request,
    token_estimate=200,
    chunk_id="title_chunk",
    priority=Priority.HIGH
)

# Normal priority request
result = rate_limiter.execute_request(
    request_func=regular_translation_request, 
    token_estimate=150,
    chunk_id="body_paragraph_1",
    priority=Priority.NORMAL
)
```

### Advanced Features

**TokenBucketLimiter:**
```python
from src.translation.rate_limiter import TokenBucketLimiter

# Direct token bucket usage
token_limiter = TokenBucketLimiter(
    tokens_per_minute=90000,
    requests_per_minute=3500
)

# Check if request can be made
if token_limiter.can_consume(150):
    print("Request can proceed")

# Consume tokens (blocking with timeout)
try:
    success = token_limiter.consume(150, blocking=True, timeout=10.0)
    if success:
        # Make your API request
        pass
except RateLimitError as e:
    print(f"Rate limit timeout: {e}")
```

**Circuit Breaker Monitoring:**
```python
from src.translation.rate_limiter import CircuitBreaker, CircuitBreakerState

circuit_breaker = CircuitBreaker(
    failure_threshold=10,
    timeout_seconds=60
)

# Record request outcomes
try:
    # Make request
    result = make_request()
    circuit_breaker.record_success()
except Exception:
    circuit_breaker.record_failure()

# Check state
state = circuit_breaker.get_state()
if state == CircuitBreakerState.OPEN:
    print("Circuit breaker is open - rejecting requests")
elif state == CircuitBreakerState.HALF_OPEN:
    print("Circuit breaker testing recovery")
```

### Integration Notes

[`RateLimitManager`](src/translation/rate_limiter.py:344) integrates with:
- [`GptTranslator`](src/translation/translator.py:59) for API request rate limiting
- [`TranslationSettings`](src/config/settings.py:1) for configuration
- OpenAI client libraries for actual API requests
- Logging system for monitoring and debugging

The rate limiter provides essential protection against API limits while maintaining high throughput and reliability for translation workflows.

---

## StreamingDocxLoader

**Source:** [`StreamingDocxLoader`](src/io/streaming_docx_loader.py:327)

### Module Overview

The [`StreamingDocxLoader`](src/io/streaming_docx_loader.py:327) class provides memory-efficient DOCX loading for large documents to prevent out-of-memory crashes. It implements document streaming with segment-based loading, memory monitoring, and automatic cleanup to handle documents that exceed available system memory.

**Key Features:**
- Segment-based document streaming for large files
- Memory monitoring with configurable limits and automatic cleanup
- Streaming registry for managing multiple concurrent streams  
- Error handling and recovery strategies
- Integration with existing DOCX processing workflows

### Class Documentation

#### StreamingDocxLoader

**Constructor:**
```python
def __init__(self, settings: Optional[TranslationSettings] = None)
```

**Parameters:**
- `settings` (Optional[TranslationSettings]): Configuration settings for streaming behavior

**Public Methods:**

##### [`should_use_streaming()`](src/io/streaming_docx_loader.py:353)

```python
def should_use_streaming(self, path: Path) -> bool
```

Determine if streaming should be used for this file.

**Parameters:**
- `path` (Path): Path to the DOCX file

**Returns:**
- `bool`: True if file size exceeds streaming threshold

##### [`load_document_streaming()`](src/io/streaming_docx_loader.py:364)

```python
def load_document_streaming(
    self, 
    path: Path, 
    *, 
    include_elements: bool = False
) -> Union[DocxDocument, DocumentLoadResult]
```

Load document using streaming approach.

**Parameters:**
- `path` (Path): Path to the DOCX document
- `include_elements` (bool): Whether to extract structured elements

**Returns:**
- `Union[DocxDocument, DocumentLoadResult]`: Document or structured load result

##### [`create_stream()`](src/io/streaming_docx_loader.py:335)

```python
@contextmanager
def create_stream(self, path: Path) -> Iterator[DocumentStream]
```

Create a document stream with proper resource management.

**Parameters:**
- `path` (Path): Path to the DOCX document

**Returns:**
- `Iterator[DocumentStream]`: Context manager yielding document stream

#### DocumentStream

**Source:** [`DocumentStream`](src/io/streaming_docx_loader.py:130)

**Constructor:**
```python
def __init__(
    self,
    docx_path: Path,
    chunk_size_mb: int = 10,
    prefetch_segments: int = 2,
    auto_cleanup: bool = True,
    memory_monitor: Optional[MemoryMonitoringService] = None,
    stream_registry: Optional[StreamRegistry] = None
)
```

**Parameters:**
- `docx_path` (Path): Path to the DOCX file
- `chunk_size_mb` (int): Size of each segment in MB
- `prefetch_segments` (int): Number of segments to prefetch
- `auto_cleanup` (bool): Enable automatic memory cleanup
- `memory_monitor` (Optional[MemoryMonitoringService]): Memory monitoring service
- `stream_registry` (Optional[StreamRegistry]): Registry for stream management

**Public Methods:**

##### [`get_memory_usage()`](src/io/streaming_docx_loader.py:304)

```python
def get_memory_usage(self) -> int
```

Get current memory usage of this stream.

**Returns:**
- `int`: Memory usage in bytes

##### [`cleanup_oldest_segments()`](src/io/streaming_docx_loader.py:292)

```python
def cleanup_oldest_segments(self) -> None
```

Cleanup oldest segments to free memory.

### Usage Examples

**Basic Streaming Usage:**
```python
from pathlib import Path
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.config import TranslationSettings

# Configure streaming settings
settings = TranslationSettings(
    enable_streaming=True,
    stream_threshold_mb=50,  # Use streaming for files > 50MB
    chunk_size_mb=10,        # 10MB segments
    prefetch_segments=2,     # Prefetch 2 segments
    max_memory_mb=500,       # Memory limit
    auto_cleanup=True
)

# Initialize streaming loader
loader = StreamingDocxLoader(settings)

# Check if file should use streaming
large_file = Path("large_document.docx")
if loader.should_use_streaming(large_file):
    print("Using streaming for large document")
    
    # Load with streaming
    result = loader.load_document_streaming(
        large_file, 
        include_elements=True
    )
    
    print(f"Loaded {len(result.elements)} elements")
    print(f"Document metadata: {result.metadata}")
```

**Manual Stream Management:**
```python
from src.io.streaming_docx_loader import StreamingDocxLoader

loader = StreamingDocxLoader()

# Create and use stream manually
with loader.create_stream(Path("document.docx")) as stream:
    segment_count = 0
    total_elements = 0
    
    for segment in stream:
        print(f"Processing segment {segment.segment_id}")
        print(f"Memory usage: {segment.get_memory_usage()} bytes")
        
        # Process segment data here
        # segment_elements = process_segment(segment)
        # total_elements += len(segment_elements)
        
        segment_count += 1
        
        # Monitor memory usage
        stream_memory = stream.get_memory_usage()
        if stream_memory > 100 * 1024 * 1024:  # 100MB
            print("High memory usage, triggering cleanup")
            stream.cleanup_oldest_segments()
    
    print(f"Processed {segment_count} segments")
```

**Memory Monitoring:**
```python
from src.io.streaming_docx_loader import StreamingDocxLoader, StreamRegistry
from src.io.streaming_errors import MemoryMonitoringService

# Initialize with memory monitoring
settings = TranslationSettings(max_memory_mb=200)
loader = StreamingDocxLoader(settings)

# Monitor multiple streams
registry = loader.stream_registry

# Process multiple documents
documents = [Path("doc1.docx"), Path("doc2.docx"), Path("doc3.docx")]

for doc_path in documents:
    if loader.should_use_streaming(doc_path):
        with loader.create_stream(doc_path) as stream:
            print(f"Processing {doc_path.name}")
            print(f"Active streams: {registry.get_stream_count()}")
            print(f"Total memory: {registry.get_total_memory_usage()} bytes")
            
            # Process stream...
            for segment in stream:
                # Handle memory pressure
                if registry.get_total_memory_usage() > 150 * 1024 * 1024:
                    registry.cleanup_all_streams()
```

**Error Handling with Recovery:**
```python
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.io.streaming_errors import (
    MemoryLimitError,
    DocumentCorruptionError,
    SegmentLoadError,
    RecoveryStrategy
)

loader = StreamingDocxLoader()

try:
    with loader.create_stream(Path("problematic.docx")) as stream:
        for segment in stream:
            # Process segment
            pass
            
except DocumentCorruptionError as e:
    print(f"Document is corrupted: {e}")
    print(f"File path: {e.file_path}")
    
except MemoryLimitError as e:
    print(f"Memory limit exceeded: {e}")
    # Try recovery
    if RecoveryStrategy.handle_memory_limit_error(e, loader.memory_monitor):
        print("Memory recovered, retrying...")
        # Retry with smaller segments
    else:
        print("Recovery failed")
        
except SegmentLoadError as e:
    print(f"Failed to load segment: {e}")
    print(f"Segment ID: {e.segment_id}")
```

### Advanced Features

**Custom Segment Processing:**
```python
class CustomDocumentProcessor:
    def __init__(self, loader: StreamingDocxLoader):
        self.loader = loader
        self.processed_elements = []
    
    def process_document(self, path: Path):
        with self.loader.create_stream(path) as stream:
            for segment in stream:
                # Custom processing logic
                elements = self._extract_elements(segment)
                self.processed_elements.extend(elements)
                
                # Optionally unload segment early
                if len(self.processed_elements) > 1000:
                    segment.unload_data()
    
    def _extract_elements(self, segment):
        # Custom element extraction logic
        return []

# Usage
processor = CustomDocumentProcessor(loader)
processor.process_document(Path("large_doc.docx"))
```

### Integration Notes

[`StreamingDocxLoader`](src/io/streaming_docx_loader.py:327) integrates with:
- [`MemoryMonitoringService`](src/io/streaming_errors.py:1) for memory tracking
- [`TranslationSettings`](src/config/settings.py:1) for configuration
- [`DocxChunker`](src/chunking/docx_chunker.py:137) for processing streamed segments
- [`DocumentLoadResult`](src/io/document_elements.py:1) for structured results

The streaming loader enables processing of very large DOCX files that would otherwise cause memory issues, making the translation system scalable for enterprise-grade documents.

---

## SafeDocxWriter

**Source:** [`SafeDocxRewriter`](src/io/safe_docx_writer.py:395)

### Module Overview

The [`SafeDocxRewriter`](src/io/safe_docx_writer.py:395) class provides advanced document formatting preservation capabilities. It maintains run-level formatting, hyperlinks, embedded objects, and document structure while applying translations to DOCX documents.

**Key Features:**
- Run-level formatting preservation with comprehensive attribute support
- Intelligent text-to-run mapping with proportional and sequential distribution
- Hyperlink and embedded object preservation
- Formatting validation and fallback mechanisms
- Detailed statistics and error reporting

### Class Documentation

#### SafeDocxRewriter

**Constructor:**
```python
def __init__(self, settings: Optional[TranslationSettings] = None)
```

**Parameters:**
- `settings` (Optional[TranslationSettings]): Configuration settings for formatting preservation

**Public Methods:**

##### [`apply_chunk_translation_safe()`](src/io/safe_docx_writer.py:409)

```python
def apply_chunk_translation_safe(
    self, 
    chunk: Chunk, 
    paragraph: Paragraph, 
    translated_text: str
) -> bool
```

Apply translation with comprehensive formatting preservation.

**Parameters:**
- `chunk` (Chunk): Source chunk with metadata
- `paragraph` (Paragraph): Target paragraph to update
- `translated_text` (str): Translated text to apply

**Returns:**
- `bool`: True if formatting preservation succeeded

**Raises:**
- `ValueError`: If chunk or paragraph is None

##### [`get_formatting_stats()`](src/io/safe_docx_writer.py:532)

```python
def get_formatting_stats(self) -> Dict[str, Union[int, float]]
```

Get formatting preservation statistics.

**Returns:**
- `Dict[str, Union[int, float]]`: Statistics including success rates

##### [`reset_stats()`](src/io/safe_docx_writer.py:541)

```python
def reset_stats(self) -> None
```

Reset formatting statistics.

#### FormattingTemplate

**Source:** [`FormattingTemplate`](src/io/safe_docx_writer.py:54)

**Class Methods:**

##### [`from_paragraph()`](src/io/safe_docx_writer.py:74)

```python
@classmethod
def from_paragraph(cls, paragraph: Paragraph) -> "FormattingTemplate"
```

Create a formatting template from a paragraph.

**Parameters:**
- `paragraph` (Paragraph): Source paragraph to analyze

**Returns:**
- [`FormattingTemplate`](src/io/safe_docx_writer.py:54): Template capturing paragraph formatting

#### RunLevelFormatter

**Source:** [`RunLevelFormatter`](src/io/safe_docx_writer.py:256)

**Constructor:**
```python
def __init__(self, settings: Optional[TranslationSettings] = None)
```

**Public Methods:**

##### [`apply_formatting_to_paragraph()`](src/io/safe_docx_writer.py:263)

```python
def apply_formatting_to_paragraph(
    self, 
    paragraph: Paragraph, 
    translated_text: str, 
    template: FormattingTemplate
) -> bool
```

Apply translated text to paragraph while preserving formatting.

**Parameters:**
- `paragraph` (Paragraph): Target paragraph
- `translated_text` (str): Text to apply
- `template` (FormattingTemplate): Formatting template to preserve

**Returns:**
- `bool`: True if formatting application succeeded

### Usage Examples

**Basic Safe Formatting:**
```python
from src.io.safe_docx_writer import SafeDocxRewriter
from src.config import TranslationSettings
from docx import Document

# Configure safe rewriter
settings = TranslationSettings(
    distribute_formatting_proportionally=True,
    preserve_hyperlinks=True,
    validate_after_change=True,
    formatting_fallback_enabled=True
)

rewriter = SafeDocxRewriter(settings)

# Apply translation with safe formatting
document = Document("formatted_document.docx")
for paragraph in document.paragraphs:
    if paragraph.text:
        # Assuming we have a chunk and translation
        success = rewriter.apply_chunk_translation_safe(
            chunk=chunk,
            paragraph=paragraph,
            translated_text=translated_text
        )
        
        if success:
            print("Formatting preserved successfully")
        else:
            print("Formatting preservation failed, fallback applied")
```

**Advanced Formatting Preservation:**
```python
from src.io.safe_docx_writer import (
    SafeDocxRewriter, 
    FormattingTemplate,
    RunLevelFormatter
)

# Create formatting template manually
template = FormattingTemplate.from_paragraph(paragraph)
print(f"Template has {len(template.run_formats)} runs")
print(f"Total length: {template.total_length}")
print(f"Has hyperlinks: {template.has_hyperlinks}")

# Apply formatting with custom template
formatter = RunLevelFormatter()
success = formatter.apply_formatting_to_paragraph(
    paragraph=paragraph,
    translated_text="Translated text with formatting",
    template=template
)
```

**Monitoring Formatting Statistics:**
```python
rewriter = SafeDocxRewriter()

# Process multiple paragraphs
for chunk, paragraph, translation in translation_data:
    rewriter.apply_chunk_translation_safe(chunk, paragraph, translation)

# Get statistics
stats = rewriter.get_formatting_stats()
print(f"Total paragraphs processed: {stats['total_paragraphs']}")
print(f"Successful preservations: {stats['successful_preservations']}")
print(f"Fallback applications: {stats['fallback_applications']}")
print(f"Formatting failures: {stats['formatting_failures']}")
print(f"Success rate: {stats['success_rate']:.2f}%")

# Reset for next batch
rewriter.reset_stats()
```

**Custom Text-to-Run Mapping:**
```python
from src.io.safe_docx_writer import TextToRunMapper, FormattingTemplate

# Configure text mapping strategy
settings = TranslationSettings(
    distribute_formatting_proportionally=False  # Use sequential distribution
)

mapper = TextToRunMapper(settings)
template = FormattingTemplate.from_paragraph(source_paragraph)

# Map translated text to runs
run_mappings = mapper.map_text_to_runs(
    translated_text="ਇਹ ਇੱਕ ਅਨੁਵਾਦਿਤ ਟੈਕਸਟ ਹੈ।",
    template=template
)

# Apply mappings manually
paragraph.clear()
for text, formatting in run_mappings:
    run = paragraph.add_run(text)
    # Apply formatting to run...
```

**Error Handling and Validation:**
```python
from src.io.safe_docx_writer import (
    SafeDocxRewriter,
    FormattingPreservationError,
    RunValidationError
)

rewriter = SafeDocxRewriter()

try:
    success = rewriter.apply_chunk_translation_safe(
        chunk=chunk,
        paragraph=paragraph, 
        translated_text=translated_text
    )
    
    if not success:
        print("Formatting preservation failed")
        # Check if fallback was applied
        stats = rewriter.get_formatting_stats()
        if stats['fallback_applications'] > 0:
            print("Fallback formatting was applied")
        else:
            print("Complete formatting failure")
            
except ValueError as e:
    print(f"Invalid input parameters: {e}")
except FormattingPreservationError as e:
    print(f"Formatting preservation error: {e}")
```

**Batch Processing with Formatting Preservation:**
```python
from pathlib import Path
from docx import Document
from src.io.safe_docx_writer import SafeDocxRewriter

def process_document_with_safe_formatting(input_path: Path, translations: dict):
    """Process document while preserving formatting."""
    
    rewriter = SafeDocxRewriter()
    document = Document(input_path)
    
    successful_translations = 0
    failed_translations = 0
    
    for paragraph in document.paragraphs:
        paragraph_id = f"para_{paragraph._element.xml}"  # Simplified ID
        
        if paragraph_id in translations:
            success = rewriter.apply_chunk_translation_safe(
                chunk=None,  # Would need actual chunk
                paragraph=paragraph,
                translated_text=translations[paragraph_id]
            )
            
            if success:
                successful_translations += 1
            else:
                failed_translations += 1
    
    # Save document
    output_path = input_path.with_suffix('.translated.docx')
    document.save(output_path)
    
    # Report statistics
    stats = rewriter.get_formatting_stats()
    print(f"Processing complete: {output_path}")
    print(f"Translations applied: {successful_translations}")
    print(f"Formatting success rate: {stats['success_rate']:.2f}%")
    
    return output_path

# Usage
result_path = process_document_with_safe_formatting(
    Path("document.docx"),
    {"para_1": "ਅਨੁਵਾਦਿਤ ਪਾਠ"}
)
```

### Integration Notes

[`SafeDocxRewriter`](src/io/safe_docx_writer.py:395) integrates with:
- [`TranslationSettings`](src/config/settings.py:1) for configuration
- [`Chunk`](src/models/chunk.py:1) for source content metadata
- [`DocxRewriter`](src/io/docx_writer.py:1) as an enhanced alternative
- [`TranslationPipeline`](src/pipeline/orchestrator.py:14) for end-to-end workflows

The safe rewriter provides essential formatting preservation capabilities that maintain document visual integrity while applying translations, critical for professional document processing workflows.

---

## Configuration and Settings

All modules use [`TranslationSettings`](src/config/settings.py:1) for configuration. Key settings include:

```python
from src.config import TranslationSettings

settings = TranslationSettings(
    # OpenAI Configuration
    openai_api_key="your-api-key",
    gpt5_model="gpt-4",
    translation_temperature=0.1,
    
    # Rate Limiting
    tokens_per_minute=90000,
    requests_per_minute=3500,
    max_queue_size=100,
    
    # Retry Configuration  
    max_retries=5,
    retry_backoff_seconds=2.0,
    
    # Streaming Configuration
    enable_streaming=True,
    stream_threshold_mb=50,
    chunk_size_mb=10,
    max_memory_mb=500,
    
    # Formatting Preservation
    distribute_formatting_proportionally=True,
    preserve_hyperlinks=True,
    validate_after_change=True,
    formatting_fallback_enabled=True
)
```

## Error Handling

The modules define comprehensive exception hierarchies:

```python
# Translation errors
from src.translation.translator import (
    TranslationError,
    TransientTranslationError, 
    NonTranslatableChunkError
)

# Rate limiting errors
from src.translation.rate_limiter import (
    RateLimitError,
    CircuitBreakerError,
    QueueFullError
)

# Formatting errors
from src.io.safe_docx_writer import (
    FormattingPreservationError,
    RunValidationError
)

# Streaming errors
from src.io.streaming_errors import (
    MemoryLimitError,
    DocumentCorruptionError,
    SegmentLoadError
)
```

## Integration Example

Here's a complete example showing integration of all major components:

```python
from pathlib import Path
from src.config import TranslationSettings
from src.pipeline.orchestrator import TranslationPipeline
from src.chunking.docx_chunker import DocxChunker
from src.translation.translator import GptTranslator
from src.translation.rate_limiter import RateLimitManager
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.io.safe_docx_writer import SafeDocxRewriter

# Configure system
settings = TranslationSettings(
    openai_api_key="your-api-key",
    enable_streaming=True,
    stream_threshold_mb=50,
    tokens_per_minute=90000,
    preserve_hyperlinks=True,
    max_retries=3
)

# Initialize components
rate_limiter = RateLimitManager(settings)
translator = GptTranslator(settings=settings, rate_limit_manager=rate_limiter)
chunker = DocxChunker()
safe_rewriter = SafeDocxRewriter(settings)

# Create pipeline
pipeline = TranslationPipeline(
    chunker=chunker,
    translator=translator
)

# Process document
glossary = {"technical term": "ਤਕਨੀਕੀ ਸ਼ਬਦ"}
result_path = pipeline.run(
    input_path=Path("document.docx"),
    glossary=glossary
)

print(f"Translation completed: {result_path}")
```

This API reference provides comprehensive documentation for developers working with the translator codebase, with detailed examples and integration guidance for each major component.