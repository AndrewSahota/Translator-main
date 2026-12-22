# Translator

Production-ready DOCX translation pipeline that preserves complex formatting while translating English content to Punjabi via OpenAI GPT models. Designed for enterprise-scale workloads with advanced memory management, rate limiting, and error recovery.

## Key capabilities

- **Memory Streaming**: Handles documents of any size without memory overflow through intelligent segment processing
- **Advanced Formatting Preservation**: Maintains fonts, colors, hyperlinks, embedded objects, and complex document structure
- **Enterprise Rate Limiting**: Token bucket algorithm with circuit breaker protection and priority queuing
- **Robust Document Parsing**: Multi-strategy parsing with automatic error recovery for corrupted files
- **Comprehensive Error Handling**: Graceful degradation, validation, and detailed logging for production reliability
- **Glossary-Driven Translation**: Enforces consistent terminology through configurable glossary mappings
- **CLI and Programmatic Access**: Full-featured command-line interface with extensive configuration options

## Repository structure

```text
translator/
├── pyproject.toml
├── glossary.example.json
├── src/
│   ├── __init__.py
│   ├── cli.py
│   ├── chunking/
│   │   ├── __init__.py
│   │   ├── docx_chunker.py
│   │   └── optimized_chunker.py
│   ├── config/
│   │   ├── __init__.py
│   │   └── settings.py
│   ├── io/
│   │   ├── __init__.py
│   │   ├── docx_loader.py
│   │   ├── docx_writer.py
│   │   ├── document_elements.py
│   │   ├── robust_docx_loader.py
│   │   ├── safe_docx_writer.py
│   │   ├── streaming_docx_loader.py
│   │   └── streaming_errors.py
│   ├── models/
│   │   ├── __init__.py
│   │   └── chunk.py
│   ├── pipeline/
│   │   ├── __init__.py
│   │   └── orchestrator.py
│   ├── translation/
│   │   ├── __init__.py
│   │   ├── prompt_builder.py
│   │   ├── rate_limiter.py
│   │   └── translator.py
│   └── utils/
│       ├── __init__.py
│       └── logging.py
├── tests/
│   ├── test_cli_pipeline.py
│   ├── test_docx_chunker.py
│   ├── test_docx_processing.py
│   ├── test_integration_fixes.py
│   ├── test_optimized_chunker.py
│   ├── test_pipeline_errors.py
│   ├── test_rate_limiting.py
│   ├── test_robust_docx_parsing.py
│   ├── test_safe_docx_writer.py
│   ├── test_streaming_docx_loader.py
│   ├── test_token_efficiency.py
│   └── test_translation_service.py
└── docs/
    ├── comprehensive_validation_report.md
    └── design/
        ├── memory_streaming_plan.md
        ├── optimized_chunking_strategy.md
        └── translation_pipeline_enhancements.md
```

> Tip: The CLI convenience script is exposed through Poetry as `translator-cli`. Run `poetry run translator-cli --help` to inspect options.

## Advanced Features

This translator has evolved into a production-ready system with sophisticated capabilities for handling large documents, complex formatting, and enterprise-scale workloads.

### Memory Streaming

- **Prevents OOM crashes** on large DOCX files through intelligent memory streaming
- **Segment-based processing** with configurable chunk sizes (default: 10MB chunks)
- **Automatic cleanup** of unused segments to maintain memory efficiency
- **Memory monitoring** with circuit breakers to prevent system overload
- **Prefetching** of upcoming segments for optimal performance

### Rate Limiting & Circuit Protection

- **Token bucket algorithm** with separate limits for tokens and requests per minute
- **Priority queuing** system for intelligent request scheduling (LOW, NORMAL, HIGH, CRITICAL)
- **Circuit breaker pattern** to protect against API failures and cascading errors
- **Backpressure handling** with queue management and automatic request dropping
- **Real-time monitoring** of rate limit statistics and system health

### Safe Formatting Preservation

- **Run-level formatting** preservation maintains fonts, colors, hyperlinks, and text styling
- **Proportional distribution** of translated text across original formatting runs
- **Hyperlink preservation** with URL and styling maintenance
- **Embedded object protection** to preserve document structure integrity
- **Validation and fallback** mechanisms ensure reliable formatting application

### Robust Document Parsing

- **Multi-strategy parsing** with automatic strategy selection (Modern, Legacy, Fallback)
- **Error recovery** mechanisms for corrupted or malformed DOCX files
- **Document health assessment** and validation before processing
- **Progressive enhancement** with graceful degradation for damaged documents
- **Tolerance levels** (strict, lenient, permissive) for different parsing scenarios

### Advanced Error Handling

- **Comprehensive logging** with configurable levels and structured output
- **Error recovery strategies** with automatic retry and fallback mechanisms
- **Memory limit monitoring** with proactive cleanup and recovery
- **Document corruption detection** with repair attempts
- **Graceful degradation** ensuring partial success even with problematic documents

## Requirements

- Python 3.11
- Poetry 1.5+ (recommended) or pip
- OpenAI account with access to the configured GPT-5 translation model

## Installation

### Using Poetry (recommended)

1. Install dependencies:

    ```bash
    poetry install
    ```

2. Activate the virtual environment (optional — `poetry run` also works):

    ```bash
    poetry shell
    ```

### Using pip

1. Create and activate a virtual environment:

    ```bash
    python -m venv .venv
    .\.venv\Scripts\activate
    ```

2. Install dependencies defined in `pyproject.toml`:

    ```bash
    pip install -e .
    ```

> Note: The project uses the OpenAI Python client (>=1.0.0). Ensure your environment has network access and the dependency installs cleanly.

## Environment configuration

Runtime settings are supplied via environment variables or a local `.env` file (auto-loaded by [TranslationSettings](src/config/settings.py:14)).

### Basic Translation Settings

| Variable | Description | Default |
| --- | --- | --- |
| `OPENAI_API_KEY` | API key for authenticating OpenAI requests. Required for real translations. | `None` (must be set). |
| `GPT5_MODEL` | Responses API model identifier. | `gpt-5.0-translation` |
| `TRANSLATION_TEMPERATURE` | Sampling temperature for model creativity. | `0.2` |
| `TRANSLATION_MAX_RETRIES` | Number of retry attempts when the API fails. | `3` |
| `TRANSLATION_RETRY_BACKOFF_SECONDS` | Initial backoff before retrying failed calls. | `1.5` |

### Memory Streaming Configuration

| Variable | Description | Default |
| --- | --- | --- |
| `ENABLE_STREAMING` | Enable memory streaming for large documents. | `True` |
| `CHUNK_SIZE_MB` | Size of document segments in megabytes. | `10` |
| `MAX_MEMORY_MB` | Maximum memory usage limit for streaming operations. | `500` |
| `PREFETCH_SEGMENTS` | Number of segments to prefetch for performance. | `2` |
| `AUTO_CLEANUP` | Automatically cleanup unused segments. | `True` |
| `STREAM_THRESHOLD_MB` | File size threshold to trigger streaming mode. | `50.0` |

### Rate Limiting Configuration

| Variable | Description | Default |
| --- | --- | --- |
| `TOKENS_PER_MINUTE` | Maximum tokens allowed per minute. | `40000` |
| `REQUESTS_PER_MINUTE` | Maximum requests allowed per minute. | `500` |
| `MAX_QUEUE_SIZE` | Maximum size of the request queue. | `1000` |
| `CIRCUIT_BREAKER_ENABLED` | Enable circuit breaker pattern for API protection. | `True` |
| `CIRCUIT_BREAKER_FAILURE_THRESHOLD` | Number of failures to trigger circuit breaker. | `10` |
| `CIRCUIT_BREAKER_TIMEOUT_SECONDS` | Circuit breaker timeout before reset attempts. | `60` |

### Safe Formatting Preservation

| Variable | Description | Default |
| --- | --- | --- |
| `PRESERVE_FONTS` | Preserve font information during translation. | `True` |
| `PRESERVE_HYPERLINKS` | Maintain hyperlinks and their styling. | `True` |
| `PRESERVE_EMBEDDED_OBJECTS` | Protect embedded objects and images. | `True` |
| `DISTRIBUTE_FORMATTING_PROPORTIONALLY` | Distribute formatting proportionally across translated text. | `True` |
| `VALIDATE_AFTER_CHANGE` | Validate formatting integrity after applying translations. | `True` |
| `USE_SAFE_FORMATTING` | Enable safe formatting preservation features. | `True` |
| `FORMATTING_FALLBACK_ENABLED` | Allow fallback to simple formatting on errors. | `True` |
| `MAX_FORMATTING_ATTEMPTS` | Maximum attempts for formatting preservation. | `3` |

### Robust DOCX Parsing Configuration

| Variable | Description | Default |
| --- | --- | --- |
| `TOLERANCE_LEVEL` | Document parsing tolerance level (strict/lenient/permissive). | `lenient` |
| `ENABLE_RECOVERY` | Enable automatic recovery for corrupted documents. | `True` |
| `PROGRESSIVE_ENHANCEMENT` | Use progressive enhancement for parsing. | `True` |
| `FALLBACK_ON_ERROR` | Fall back to simpler parsing on errors. | `True` |
| `PARSING_STRATEGY` | Parsing strategy selection (modern/legacy/auto). | `auto` |
| `MAX_PARSING_ATTEMPTS` | Maximum parsing attempts before giving up. | `3` |
| `ENABLE_ROBUST_PARSING` | Enable robust parsing with error recovery. | `True` |
| `LOG_PARSING_FAILURES` | Log detailed information about parsing failures. | `True` |
| `VALIDATE_DOCUMENT_INTEGRITY` | Validate document structure before processing. | `True` |

Example `.env`:

```env
# Basic Translation Settings
OPENAI_API_KEY=sk-your-key
GPT5_MODEL=gpt-5.0-translation
TRANSLATION_TEMPERATURE=0.2
TRANSLATION_MAX_RETRIES=3
TRANSLATION_RETRY_BACKOFF_SECONDS=1.5

# Memory Streaming Configuration
ENABLE_STREAMING=true
CHUNK_SIZE_MB=10
MAX_MEMORY_MB=500
PREFETCH_SEGMENTS=2
AUTO_CLEANUP=true
STREAM_THRESHOLD_MB=50.0

# Rate Limiting Configuration
TOKENS_PER_MINUTE=40000
REQUESTS_PER_MINUTE=500
MAX_QUEUE_SIZE=1000
CIRCUIT_BREAKER_ENABLED=true
CIRCUIT_BREAKER_FAILURE_THRESHOLD=10
CIRCUIT_BREAKER_TIMEOUT_SECONDS=60

# Safe Formatting Preservation
PRESERVE_FONTS=true
PRESERVE_HYPERLINKS=true
PRESERVE_EMBEDDED_OBJECTS=true
DISTRIBUTE_FORMATTING_PROPORTIONALLY=true
VALIDATE_AFTER_CHANGE=true
USE_SAFE_FORMATTING=true
FORMATTING_FALLBACK_ENABLED=true
MAX_FORMATTING_ATTEMPTS=3

# Robust DOCX Parsing Configuration
TOLERANCE_LEVEL=lenient
ENABLE_RECOVERY=true
PROGRESSIVE_ENHANCEMENT=true
FALLBACK_ON_ERROR=true
PARSING_STRATEGY=auto
MAX_PARSING_ATTEMPTS=3
ENABLE_ROBUST_PARSING=true
LOG_PARSING_FAILURES=true
VALIDATE_DOCUMENT_INTEGRITY=true
```

## Running the translator CLI

The CLI wraps the [TranslationPipeline.run()](src/pipeline/orchestrator.py:45) workflow.

### Basic usage (Poetry)

```bash
poetry run translator-cli --input path/to/source.docx
```

### Explicit output path

```bash
poetry run translator-cli --input path/to/source.docx --output path/to/output.docx
```

If `--output` is omitted, the pipeline saves to `<input_stem>_translated.docx` alongside the source file.

### Loading a glossary

Provide a JSON file mapping English phrases to preferred Punjabi equivalents. The mapping is passed directly to [ChunkTranslationService.translate_document()](src/translation/translator.py:166).

Sample file (`glossary.json`):

```json
{"Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "World": "ਸੰਸਾਰ"}
```

Usage:

```bash
poetry run translator-cli --input source.docx --glossary glossary.json
```

### Controlling log verbosity

Set `--log-level` to one of the standard Python logging levels (e.g., DEBUG, INFO, WARNING).

### Alternative invocation without Poetry

If dependencies were installed with pip, run the CLI module directly:

```bash
python -m src.cli --input path/to/source.docx
```

## Testing

Execute the full test suite (unit and integration doubles):

```bash
poetry run pytest
```

Or, without Poetry:

```bash
python -m pytest
```

## How the pipeline works

### Standard Pipeline (Small Documents)

1. **Document Loading**: [DocxLoader.load_document()](src/io/docx_loader.py:14) reads the source DOCX into memory
2. **Chunking**: [DocxChunker.extract_chunks()](src/chunking/docx_chunker.py:18) identifies paragraphs, table cells, headers, and footers
3. **Translation**: [GptTranslator.translate_chunks()](src/translation/translator.py:62) issues rate-limited GPT requests with glossary guidance
4. **Safe Formatting**: [SafeDocxRewriter.apply_chunk_translation_safe()](src/io/safe_docx_writer.py:409) preserves formatting while applying translations
5. **Document Saving**: [DocxPersistence.save_document()](src/io/docx_writer.py:20) writes the translated document to disk

### Streaming Pipeline (Large Documents)

1. **Streaming Detection**: [StreamingDocxLoader.should_use_streaming()](src/io/streaming_docx_loader.py:353) determines if streaming is needed based on file size
2. **Stream Creation**: [DocumentStream](src/io/streaming_docx_loader.py:130) segments the document into manageable chunks
3. **Memory-Aware Processing**: Segments are loaded/unloaded dynamically with automatic cleanup to prevent OOM
4. **Rate-Limited Translation**: Each segment is translated through the [RateLimitManager](src/translation/rate_limiter.py:344) with circuit breaker protection
5. **Incremental Assembly**: Translated segments are reassembled while preserving document structure

### Advanced Workflow Features

#### Rate Limiting Integration
- **Token Bucket Algorithm**: [TokenBucketLimiter](src/translation/rate_limiter.py:83) manages API rate limits
- **Priority Queuing**: Requests are queued with priority levels (CRITICAL > HIGH > NORMAL > LOW)
- **Circuit Breaker**: [CircuitBreaker](src/translation/rate_limiter.py:182) protects against API failures

#### Error Recovery Mechanisms
- **Robust Parsing**: [RobustDocxLoader](src/io/robust_docx_loader.py:733) handles corrupted documents with multiple parsing strategies
- **Document Validation**: [DocumentValidator](src/io/robust_docx_loader.py:434) assesses document health before processing
- **Progressive Enhancement**: Failed parsing attempts automatically degrade to simpler strategies
- **Memory Recovery**: [MemoryMonitoringService](src/io/streaming_errors.py:24) handles memory limit errors

#### Safe Formatting Preservation
- **Template Extraction**: [FormattingTemplate.from_paragraph()](src/io/safe_docx_writer.py:75) captures original formatting
- **Run Mapping**: [TextToRunMapper](src/io/safe_docx_writer.py:130) distributes translated text proportionally across runs
- **Validation**: Formatting integrity is verified after application with fallback mechanisms

### Performance Optimizations

- **Prefetching**: Upcoming document segments are pre-loaded for seamless processing
- **Memory Monitoring**: Real-time memory usage tracking prevents system overload
- **Intelligent Cleanup**: Unused segments are automatically unloaded based on access patterns
- **Request Optimization**: Token estimation and batching minimize API overhead

## Current Limitations

- **Language Support**: Currently optimized for English → Punjabi translation; other language pairs require prompt template modifications
- **API Dependency**: Requires OpenAI API access; offline or alternative LLM backends not yet implemented
- **Document Complexity**: Very complex documents with heavy embedded objects may require manual preprocessing
- **Concurrent Processing**: Translation remains sequential to respect API rate limits and ensure quality

## Advanced Capabilities Implemented

- ✅ **Memory Streaming**: Handles documents of any size without OOM crashes
- ✅ **Rate Limiting**: Comprehensive token bucket and circuit breaker protection
- ✅ **Safe Formatting**: Preserves complex formatting, fonts, hyperlinks, and embedded objects
- ✅ **Robust Parsing**: Multi-strategy parsing with error recovery for corrupted documents
- ✅ **Advanced Error Handling**: Comprehensive logging, validation, and graceful degradation
- ✅ **Production Ready**: Full monitoring, statistics, and enterprise-scale reliability

## Future Enhancements

- **Multi-Language Support**: Configurable language pairs and prompt templates
- **Alternative LLM Backends**: Support for local models, Azure OpenAI, and other providers
- **Parallel Processing**: Intelligent batching and concurrent translation for maximum throughput
- **Advanced UI**: Web interface for document upload, translation management, and monitoring
- **Enterprise Features**: SSO integration, audit logging, and workflow management

## Troubleshooting

### Common Issues

**Authentication Errors**
- Verify `OPENAI_API_KEY` is set and valid before running the CLI
- Check API quota and billing status if requests are being rejected

**Memory Issues**
- For large documents, ensure `ENABLE_STREAMING=true` and adjust `CHUNK_SIZE_MB` as needed
- Monitor memory usage with `MAX_MEMORY_MB` setting and enable `AUTO_CLEANUP=true`
- If memory errors persist, reduce `PREFETCH_SEGMENTS` and `CHUNK_SIZE_MB`

**Rate Limiting Problems**
- Adjust `TOKENS_PER_MINUTE` and `REQUESTS_PER_MINUTE` based on your API tier
- Enable `CIRCUIT_BREAKER_ENABLED=true` to prevent cascading failures
- Check rate limit statistics in debug logs to optimize settings

**Document Parsing Failures**
- Enable robust parsing with `ENABLE_ROBUST_PARSING=true`
- Try different tolerance levels: `TOLERANCE_LEVEL=lenient` or `permissive`
- Use `LOG_PARSING_FAILURES=true` to diagnose specific issues
- For corrupted documents, ensure `ENABLE_RECOVERY=true` and `FALLBACK_ON_ERROR=true`

**Formatting Issues**
- Enable safe formatting with `USE_SAFE_FORMATTING=true`
- Verify `PRESERVE_FONTS=true` and `PRESERVE_HYPERLINKS=true` for complex documents
- If formatting fails, `FORMATTING_FALLBACK_ENABLED=true` provides graceful degradation
- Use `VALIDATE_AFTER_CHANGE=true` to catch formatting errors early

### Debugging Commands

**Detailed Logging**
```bash
poetry run translator-cli --input document.docx --log-level DEBUG
```

**Memory Streaming Analysis**
```bash
# Enable streaming with detailed logging
ENABLE_STREAMING=true LOG_PARSING_FAILURES=true poetry run translator-cli --input large_doc.docx --log-level DEBUG
```

**Rate Limiting Diagnostics**
```bash
# Monitor rate limiting behavior
TOKENS_PER_MINUTE=10000 CIRCUIT_BREAKER_ENABLED=true poetry run translator-cli --input document.docx --log-level DEBUG
```

**Test Dependencies**
- Ensure python-docx dependencies can create temporary files (Windows Defender may interfere)
- Run tests with `poetry run pytest -v` for detailed test output
- Use `poetry run pytest --log-level DEBUG` for comprehensive test logging
