# Advanced Usage and Troubleshooting Guide

This comprehensive guide covers advanced configuration, performance optimization, troubleshooting, and debugging techniques for the translator program.

## Table of Contents

1. [Advanced Configuration Guide](#advanced-configuration-guide)
2. [Performance Optimization](#performance-optimization)
3. [Advanced Features Usage](#advanced-features-usage)
4. [Common Use Case Scenarios](#common-use-case-scenarios)
5. [Comprehensive Troubleshooting](#comprehensive-troubleshooting)
6. [Debugging and Diagnostics](#debugging-and-diagnostics)

## Advanced Configuration Guide

### Core Translation Settings

The translator supports extensive configuration through environment variables or `.env` file:

```bash
# API Configuration
OPENAI_API_KEY=your_api_key_here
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

# Safe Formatting Configuration
PRESERVE_FONTS=true
PRESERVE_HYPERLINKS=true
PRESERVE_EMBEDDED_OBJECTS=true
DISTRIBUTE_FORMATTING_PROPORTIONALLY=true
VALIDATE_AFTER_CHANGE=true
USE_SAFE_FORMATTING=true
FORMATTING_FALLBACK_ENABLED=true
MAX_FORMATTING_ATTEMPTS=3

# Robust DOCX Parsing Configuration
TOLERANCE_LEVEL=lenient  # strict, lenient, permissive
ENABLE_RECOVERY=true
PROGRESSIVE_ENHANCEMENT=true
FALLBACK_ON_ERROR=true
PARSING_STRATEGY=auto  # modern, legacy, auto
MAX_PARSING_ATTEMPTS=3
ENABLE_ROBUST_PARSING=true
LOG_PARSING_FAILURES=true
VALIDATE_DOCUMENT_INTEGRITY=true
```

### Configuration for Different Use Cases

#### Small Documents (< 10MB)
```bash
ENABLE_STREAMING=false
USE_SAFE_FORMATTING=true
ENABLE_ROBUST_PARSING=false
TOKENS_PER_MINUTE=10000
REQUESTS_PER_MINUTE=100
```

#### Large Documents (50MB+)
```bash
ENABLE_STREAMING=true
CHUNK_SIZE_MB=5
MAX_MEMORY_MB=1000
STREAM_THRESHOLD_MB=25.0
PREFETCH_SEGMENTS=1
AUTO_CLEANUP=true
```

#### Batch Processing
```bash
TOKENS_PER_MINUTE=60000
REQUESTS_PER_MINUTE=1000
MAX_QUEUE_SIZE=2000
CIRCUIT_BREAKER_ENABLED=true
CIRCUIT_BREAKER_FAILURE_THRESHOLD=20
```

#### Complex Formatting Documents
```bash
USE_SAFE_FORMATTING=true
PRESERVE_FONTS=true
PRESERVE_HYPERLINKS=true
PRESERVE_EMBEDDED_OBJECTS=true
DISTRIBUTE_FORMATTING_PROPORTIONALLY=true
MAX_FORMATTING_ATTEMPTS=5
```

#### Problematic/Corrupted Documents
```bash
ENABLE_ROBUST_PARSING=true
TOLERANCE_LEVEL=permissive
ENABLE_RECOVERY=true
FALLBACK_ON_ERROR=true
MAX_PARSING_ATTEMPTS=5
LOG_PARSING_FAILURES=true
```

## Performance Optimization

### Memory Usage Optimization

#### Enable Streaming for Large Documents
```python
# Automatic streaming based on file size
settings = TranslationSettings(
    enable_streaming=True,
    stream_threshold_mb=50.0,  # Stream files > 50MB
    chunk_size_mb=10,          # Process 10MB chunks
    max_memory_mb=500,         # Memory limit
    auto_cleanup=True          # Automatic memory cleanup
)
```

#### Memory Monitoring
```python
from src.io.streaming_errors import MemoryMonitoringService

# Monitor memory usage during processing
memory_monitor = MemoryMonitoringService(
    max_memory_mb=1000,
    warning_threshold=0.8,     # Warn at 80%
    critical_threshold=0.95    # Critical at 95%
)

# Take memory snapshots
snapshot = memory_monitor.take_snapshot(
    streaming_memory_mb=current_usage,
    segment_count=segment_count,
    active_streams=stream_count
)
```

### API Rate Limiting Strategies

#### Different API Tiers Configuration

**Free Tier (3 RPM, 200 TPM)**
```bash
TOKENS_PER_MINUTE=180        # Buffer for safety
REQUESTS_PER_MINUTE=2        # Buffer for safety
MAX_QUEUE_SIZE=50
CIRCUIT_BREAKER_FAILURE_THRESHOLD=3
```

**Paid Tier (3,500 RPM, 90,000 TPM)**
```bash
TOKENS_PER_MINUTE=80000      # Buffer for safety
REQUESTS_PER_MINUTE=3000     # Buffer for safety
MAX_QUEUE_SIZE=1000
CIRCUIT_BREAKER_FAILURE_THRESHOLD=50
```

**Enterprise Tier (High limits)**
```bash
TOKENS_PER_MINUTE=200000
REQUESTS_PER_MINUTE=10000
MAX_QUEUE_SIZE=5000
CIRCUIT_BREAKER_FAILURE_THRESHOLD=100
```

#### Rate Limiting Best Practices

1. **Monitor Circuit Breaker State**:
```python
translator = GptTranslator(settings=settings)
if translator.is_rate_limiter_healthy():
    # Proceed with translation
    pass
else:
    # Wait or implement backoff strategy
    time.sleep(60)
```

2. **Get Rate Limiting Statistics**:
```python
stats = translator.get_rate_limit_stats()
print(f"Tokens used: {stats.tokens_used}")
print(f"Requests made: {stats.requests_made}")
print(f"Queue size: {stats.queue_size}")
print(f"Circuit breaker: {stats.circuit_breaker_state}")
```

### Parallel Processing Considerations

#### Batch Processing Multiple Documents
```python
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

def process_document(doc_path):
    try:
        pipeline = build_translation_pipeline()
        output_path = doc_path.with_suffix('.translated.docx')
        return pipeline.run(doc_path, output_path, glossary)
    except Exception as e:
        return f"Failed {doc_path}: {e}"

# Process multiple documents with controlled concurrency
documents = [Path(f) for f in os.listdir("documents") if f.endswith('.docx')]

with ThreadPoolExecutor(max_workers=3) as executor:  # Limit concurrent API calls
    futures = [executor.submit(process_document, doc) for doc in documents]
    
    for future in as_completed(futures):
        result = future.result()
        print(f"Completed: {result}")
```

### Caching and Reuse Strategies

#### Translation Pipeline Reuse
```python
# Reuse pipeline instance to avoid re-initialization
pipeline = build_translation_pipeline()

for doc_path in document_paths:
    # Reuse same pipeline instance
    result = pipeline.run(doc_path, output_path, glossary)
```

## Advanced Features Usage

### Memory Streaming Mode

#### When to Use Streaming
- Documents larger than 50MB
- Limited memory environments
- Processing multiple large documents
- Memory-constrained servers

#### Streaming Configuration Example
```python
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.config.settings import TranslationSettings

settings = TranslationSettings(
    enable_streaming=True,
    chunk_size_mb=5,           # Smaller chunks for memory efficiency
    max_memory_mb=200,         # Strict memory limit
    prefetch_segments=1,       # Minimal prefetching
    auto_cleanup=True,         # Aggressive cleanup
    stream_threshold_mb=25.0   # Lower threshold
)

loader = StreamingDocxLoader(settings)

# Check if streaming is recommended
if loader.should_use_streaming(document_path):
    print("Using streaming mode for large document")
    result = loader.load_document_streaming(document_path, include_elements=True)
else:
    print("Using standard loading")
    result = loader._load_document_monitored(document_path)
```

#### Manual Stream Management
```python
with loader.create_stream(document_path) as stream:
    for segment in stream:
        # Process segment
        print(f"Processing segment {segment.segment_id}")
        
        # Check memory usage
        memory_usage = stream.get_memory_usage()
        print(f"Current memory usage: {memory_usage / (1024*1024):.1f} MB")
        
        # Manual cleanup if needed
        if memory_usage > 100 * 1024 * 1024:  # 100MB
            stream.cleanup_oldest_segments()
```

### Circuit Breaker and Rate Limiting

#### Circuit Breaker Configuration
```python
from src.translation.rate_limiter import RateLimitManager, CircuitBreaker

# Configure circuit breaker
settings = TranslationSettings(
    circuit_breaker_enabled=True,
    circuit_breaker_failure_threshold=10,  # Open after 10 failures
    circuit_breaker_timeout_seconds=60     # Try again after 60s
)

rate_manager = RateLimitManager(settings)

# Monitor circuit breaker state
if rate_manager.is_healthy():
    print("Circuit breaker is closed - API calls allowed")
else:
    print("Circuit breaker is open - API calls blocked")
```

#### Advanced Rate Limiting
```python
from src.translation.rate_limiter import Priority

# Execute request with priority
try:
    result = rate_manager.execute_request(
        request_func=lambda: api_call(),
        token_estimate=1000,
        chunk_id="important_chunk",
        priority=Priority.HIGH,      # High priority request
        timeout=120.0               # 2 minute timeout
    )
except CircuitBreakerError:
    print("Circuit breaker is open")
except RateLimitError:
    print("Rate limit exceeded")
except QueueFullError:
    print("Request queue is full")
```

### Custom Glossary Management

#### Glossary File Format
```json
{
  "Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ",
  "Thank you": "ਧੰਨਵਾਦ",
  "Good morning": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ",
  "Bible": "ਬਾਈਬਲ",
  "Jesus Christ": "ਯਿਸੂ ਮਸੀਹ",
  "Church": "ਕਲੀਸਿਯਾ"
}
```

#### Dynamic Glossary Loading
```python
import json
from pathlib import Path

def load_domain_specific_glossary(domain: str) -> dict:
    """Load domain-specific terminology."""
    glossary_file = Path(f"glossaries/{domain}_glossary.json")
    if glossary_file.exists():
        with open(glossary_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

# Load different glossaries for different document types
def get_glossary_for_document(doc_path: Path) -> dict:
    if 'medical' in doc_path.name.lower():
        return load_domain_specific_glossary('medical')
    elif 'legal' in doc_path.name.lower():
        return load_domain_specific_glossary('legal')
    elif 'christian' in doc_path.name.lower():
        return load_domain_specific_glossary('christian')
    else:
        return load_domain_specific_glossary('general')
```

### Error Recovery and Resilience

#### Robust Document Parsing
```python
from src.io.robust_docx_loader import RobustDocxLoader, ParsingStrategy, ToleranceLevel

# Configure robust parsing for problematic documents
settings = TranslationSettings(
    enable_robust_parsing=True,
    tolerance_level='permissive',    # Most tolerant
    enable_recovery=True,
    fallback_on_error=True,
    parsing_strategy='auto',         # Auto-select best strategy
    max_parsing_attempts=5,
    log_parsing_failures=True
)

loader = RobustDocxLoader(settings)

try:
    result = loader.load_document_robust(document_path, include_elements=True)
    
    # Check if recovery was used
    if result.metadata.statistics.get('recovery_actions'):
        print(f"Recovery actions taken: {result.metadata.statistics['recovery_actions']}")
    
    parsing_strategy = result.metadata.statistics.get('parsing_strategy')
    print(f"Used parsing strategy: {parsing_strategy}")
    
except RuntimeError as e:
    print(f"Document parsing failed completely: {e}")
```

#### Safe Formatting with Fallback
```python
from src.io.safe_docx_writer import SafeDocxRewriter

# Configure safe formatting with fallback
settings = TranslationSettings(
    use_safe_formatting=True,
    formatting_fallback_enabled=True,
    max_formatting_attempts=3,
    validate_after_change=True
)

safe_rewriter = SafeDocxRewriter(settings)

# Apply translation with safe formatting
success = safe_rewriter.apply_chunk_translation_safe(
    chunk=chunk,
    paragraph=paragraph,
    translated_text="ਅਨੁਵਾਦਿਤ ਟੈਕਸਟ"
)

# Check formatting statistics
stats = safe_rewriter.get_formatting_stats()
print(f"Success rate: {stats['success_rate']:.1f}%")
print(f"Fallback used: {stats['fallback_applications']} times")
```

## Common Use Case Scenarios

### Batch Processing Multiple Documents

#### Basic Batch Processing
```python
#!/usr/bin/env python3
"""Batch process multiple DOCX files."""

import os
import sys
from pathlib import Path
from src.config import build_translation_pipeline

def batch_translate(input_dir: Path, output_dir: Path, glossary_path: Path = None):
    """Batch translate all DOCX files in a directory."""
    
    # Load glossary once
    glossary = None
    if glossary_path and glossary_path.exists():
        import json
        with open(glossary_path, 'r', encoding='utf-8') as f:
            glossary = json.load(f)
    
    # Create output directory
    output_dir.mkdir(exist_ok=True)
    
    # Build pipeline once
    pipeline = build_translation_pipeline()
    
    # Process all DOCX files
    docx_files = list(input_dir.glob("*.docx"))
    print(f"Found {len(docx_files)} DOCX files to process")
    
    for i, input_file in enumerate(docx_files, 1):
        print(f"Processing {i}/{len(docx_files)}: {input_file.name}")
        
        output_file = output_dir / f"{input_file.stem}_translated.docx"
        
        try:
            result = pipeline.run(input_file, output_file, glossary)
            print(f"  ✓ Completed: {result}")
        except Exception as e:
            print(f"  ✗ Failed: {e}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python batch_translate.py <input_dir> <output_dir> [glossary.json]")
        sys.exit(1)
    
    input_dir = Path(sys.argv[1])
    output_dir = Path(sys.argv[2])
    glossary_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    
    batch_translate(input_dir, output_dir, glossary_path)
```

### Handling Very Large Documents (>100MB)

#### Configuration for Large Documents
```python
# Specialized settings for very large documents
large_doc_settings = TranslationSettings(
    # Streaming configuration
    enable_streaming=True,
    chunk_size_mb=2,              # Smaller chunks
    max_memory_mb=2000,           # Higher memory limit
    stream_threshold_mb=10.0,     # Lower threshold
    prefetch_segments=0,          # No prefetching
    auto_cleanup=True,
    
    # Rate limiting for large documents
    tokens_per_minute=30000,      # Conservative rate
    requests_per_minute=300,
    max_queue_size=2000,
    
    # Robust parsing for complex large docs
    enable_robust_parsing=True,
    tolerance_level='permissive',
    fallback_on_error=True,
    max_parsing_attempts=3,
    
    # Safe formatting
    use_safe_formatting=True,
    formatting_fallback_enabled=True
)

def process_large_document(doc_path: Path, output_path: Path, glossary: dict = None):
    """Process very large documents with specialized handling."""
    
    file_size_mb = doc_path.stat().st_size / (1024 * 1024)
    print(f"Processing large document: {file_size_mb:.1f} MB")
    
    # Build pipeline with large document settings
    pipeline = build_translation_pipeline(large_doc_settings)
    
    try:
        with performance_monitor(f"Large document ({file_size_mb:.1f}MB)"):
            result = pipeline.run(doc_path, output_path, glossary)
        
        return result
        
    except MemoryError:
        print("Memory error - trying with more aggressive streaming settings")
        
        # Even more aggressive settings
        emergency_settings = TranslationSettings(
            enable_streaming=True,
            chunk_size_mb=1,              # Very small chunks
            max_memory_mb=500,            # Lower memory limit
            stream_threshold_mb=5.0,      # Very low threshold
            prefetch_segments=0,
            auto_cleanup=True
        )
        
        emergency_pipeline = build_translation_pipeline(emergency_settings)
        return emergency_pipeline.run(doc_path, output_path, glossary)
```

### Processing Documents with Complex Formatting

#### Specialized Configuration for Complex Formatting
```python
complex_formatting_settings = TranslationSettings(
    # Safe formatting with maximum preservation
    use_safe_formatting=True,
    preserve_fonts=True,
    preserve_hyperlinks=True,
    preserve_embedded_objects=True,
    distribute_formatting_proportionally=True,
    validate_after_change=True,
    formatting_fallback_enabled=True,
    max_formatting_attempts=5,
    
    # Robust parsing for complex structures
    enable_robust_parsing=True,
    tolerance_level='lenient',
    parsing_strategy='modern',
    enable_recovery=True
)

def process_complex_document(doc_path: Path, output_path: Path, glossary: dict = None):
    """Process documents with complex formatting."""
    
    print(f"Processing complex document: {doc_path.name}")
    
    # Use specialized settings
    pipeline = build_translation_pipeline(complex_formatting_settings)
    
    try:
        result = pipeline.run(doc_path, output_path, glossary)
        return result
        
    except Exception as e:
        print(f"Complex document processing failed: {e}")
        
        # Try with fallback settings
        fallback_settings = TranslationSettings(
            use_safe_formatting=True,
            formatting_fallback_enabled=True,
            enable_robust_parsing=True,
            tolerance_level='permissive',
            fallback_on_error=True
        )
        
        fallback_pipeline = build_translation_pipeline(fallback_settings)
        return fallback_pipeline.run(doc_path, output_path, glossary)
```

### Dealing with Corrupted or Malformed DOCX Files

#### Robust Processing Pipeline
```python
def process_problematic_document(doc_path: Path, output_path: Path, glossary: dict = None):
    """Handle corrupted or malformed DOCX files with progressive fallback."""
    
    print(f"Processing potentially problematic document: {doc_path.name}")
    
    # Progressive settings from strict to permissive
    strategies = [
        # Strategy 1: Modern with lenient tolerance
        TranslationSettings(
            enable_robust_parsing=True,
            tolerance_level='lenient',
            parsing_strategy='modern',
            enable_recovery=True,
            max_parsing_attempts=3
        ),
        
        # Strategy 2: Legacy with permissive tolerance
        TranslationSettings(
            enable_robust_parsing=True,
            tolerance_level='permissive',
            parsing_strategy='legacy',
            enable_recovery=True,
            fallback_on_error=True,
            max_parsing_attempts=3
        ),
        
        # Strategy 3: Fallback with maximum tolerance
        TranslationSettings(
            enable_robust_parsing=True,
            tolerance_level='permissive',
            parsing_strategy='fallback',
            enable_recovery=True,
            fallback_on_error=True,
            max_parsing_attempts=5,
            use_safe_formatting=False  # Disable complex formatting
        )
    ]
    
    for i, settings in enumerate(strategies, 1):
        try:
            print(f"Attempting strategy {i}/3...")
            pipeline = build_translation_pipeline(settings)
            result = pipeline.run(doc_path, output_path, glossary)
            print(f"✓ Success with strategy {i}")
            return result
            
        except Exception as e:
            print(f"✗ Strategy {i} failed: {e}")
            if i < len(strategies):
                continue
            else:
                # All strategies failed
                print(f"All recovery strategies failed for {doc_path.name}")
                raise RuntimeError(f"Complete failure processing {doc_path.name}: {e}")
```

## Comprehensive Troubleshooting

### Common Error Messages and Solutions

#### API-Related Errors

**Error: "OpenAI API key is required but not provided"**
```bash
# Solution: Set API key in environment
export OPENAI_API_KEY="your_api_key_here"

# Or in .env file:
echo "OPENAI_API_KEY=your_api_key_here" >> .env
```

**Error: "Rate limit exceeded"**
```bash
# Solution: Adjust rate limiting settings
TOKENS_PER_MINUTE=10000          # Reduce rate
REQUESTS_PER_MINUTE=50           # Reduce rate
CIRCUIT_BREAKER_ENABLED=true     # Enable protection
```

**Error: "Circuit breaker is open"**
```python
# Solution: Check circuit breaker status and wait
translator = GptTranslator(settings=settings)
if not translator.is_rate_limiter_healthy():
    print("Waiting for circuit breaker to reset...")
    time.sleep(60)  # Wait for timeout period
```

#### Memory-Related Errors

**Error: "Memory limit exceeded" or MemoryError**
```bash
# Solution: Enable streaming and reduce memory limits
ENABLE_STREAMING=true
CHUNK_SIZE_MB=5                  # Smaller chunks
MAX_MEMORY_MB=200               # Lower limit
STREAM_THRESHOLD_MB=10.0        # Lower threshold
AUTO_CLEANUP=true
```

**Error: "Failed to load document segment"**
```python
# Solution: Use robust parsing or reduce chunk size
settings = TranslationSettings(
    enable_streaming=True,
    chunk_size_mb=2,            # Very small chunks
    enable_robust_parsing=True,
    tolerance_level='permissive'
)
```

#### Document Parsing Errors

**Error: "Invalid DOCX file format" or DocumentCorruptionError**
```bash
# Solution: Enable robust parsing with recovery
ENABLE_ROBUST_PARSING=true
TOLERANCE_LEVEL=permissive
ENABLE_RECOVERY=true
FALLBACK_ON_ERROR=true
MAX_PARSING_ATTEMPTS=5
```

**Error: "Document structure integrity issues detected"**
```python
# Solution: Use progressive parsing strategies
from src.io.robust_docx_loader import RobustDocxLoader

settings = TranslationSettings(
    enable_robust_parsing=True,
    parsing_strategy='auto',     # Let system choose best strategy
    enable_recovery=True,
    max_parsing_attempts=5
)
```

#### Formatting Preservation Errors

**Error: "Formatting preservation failed"**
```bash
# Solution: Enable fallback formatting
USE_SAFE_FORMATTING=true
FORMATTING_FALLBACK_ENABLED=true
MAX_FORMATTING_ATTEMPTS=5
VALIDATE_AFTER_CHANGE=false     # Disable strict validation
```

**Error: "Run validation failed"**
```python
# Solution: Use proportional distribution or disable complex formatting
settings = TranslationSettings(
    use_safe_formatting=True,
    distribute_formatting_proportionally=False,  # Use sequential
    formatting_fallback_enabled=True
)
```

### Performance Issues and Optimization

#### Slow Processing
```bash
# Diagnosis: Check if streaming is enabled for large files
ENABLE_STREAMING=true
STREAM_THRESHOLD_MB=25.0        # Lower threshold

# Diagnosis: Increase API rate limits if you have higher tiers
TOKENS_PER_MINUTE=80000         # Adjust based on your API tier
REQUESTS_PER_MINUTE=3000
```

#### High Memory Usage
```bash
# Solution: Aggressive memory management
CHUNK_SIZE_MB=2                 # Smaller chunks
MAX_MEMORY_MB=500              # Strict limit
PREFETCH_SEGMENTS=0            # No prefetching
AUTO_CLEANUP=true
```

#### Slow API Responses
```bash
# Solution: Optimize rate limiting and retry settings
TRANSLATION_RETRY_BACKOFF_SECONDS=0.5    # Faster retries
TRANSLATION_MAX_RETRIES=5               # More retries
CIRCUIT_BREAKER_TIMEOUT_SECONDS=30      # Shorter timeout
```

### Configuration Validation Errors

#### Invalid Configuration Values
```python
# Validation script to check configuration
def validate_configuration():
    """Validate configuration settings."""
    try:
        settings = TranslationSettings()
        
        # Check required settings
        if not settings.openai_api_key:
            print("❌ Missing OPENAI_API_KEY")
            return False
        
        # Check numeric ranges
        if settings.chunk_size_mb <= 0:
            print("❌ CHUNK_SIZE_MB must be positive")
            return False
            
        if settings.max_memory_mb < settings.chunk_size_mb:
            print("❌ MAX_MEMORY_MB must be larger than CHUNK_SIZE_MB")
            return False
        
        # Check enum values
        valid_tolerance = ['strict', 'lenient', 'permissive']
        if settings.tolerance_level not in valid_tolerance:
            print(f"❌ TOLERANCE_LEVEL must be one of: {valid_tolerance}")
            return False
            
        print("✅ Configuration is valid")
        return True
        
    except Exception as e:
        print(f"❌ Configuration error: {e}")
        return False
```

## Debugging and Diagnostics

### Using the Debug Script

The included debug script ([`scripts/debug-translation.py`](scripts/debug-translation.py)) provides comprehensive system diagnostics:

```bash
# Basic environment and configuration check
python scripts/debug-translation.py

# Analyze a specific document
python scripts/debug-translation.py --file document.docx

# Test API connection (uses credits)
python scripts/debug-translation.py --file document.docx --test-api

# Skip chunking test for faster diagnosis
python scripts/debug-translation.py --file document.docx --skip-chunking
```

#### Debug Script Output Analysis

**Environment Check Results:**
```
🔍 Environment Check
==========================================
Python version: 3.11.5
Available memory: 8192 MB
Total memory: 16384 MB
OpenAI API key: ********************abcd1234
✅ .env file: Found (245 bytes)
```

**Configuration Check Results:**
```
⚙️  Configuration Check
==========================================
✅ Configuration loaded successfully
Model: gpt-5.0-translation
Temperature: 0.2
Max retries: 3
Streaming enabled: True
Tokens per minute: 40000
Requests per minute: 500
Robust parsing: True
Safe formatting: True
```

**Document Loading Results:**
```
📄 Document Loading Check: document.docx
==========================================
File size: 15.2 MB
✅ Basic loading: Success (245 paragraphs)
✅ Robust loading: Success (health: HEALTHY)
📊 Streaming recommended: True
```

### Enabling Detailed Logging

#### Configure Comprehensive Logging
```python
import logging
from src.utils.logging import get_logger

# Set up comprehensive logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('translator.log'),
        logging.StreamHandler()
    ]
)

# Get application loggers
main_logger = get_logger()
rate_limit_logger = get_logger('src.translation.rate_limiter')
streaming_logger = get_logger('src.io.streaming_docx_loader')

# Enable specific debug logging
rate_limit_logger.setLevel(logging.DEBUG)
streaming_logger.setLevel(logging.DEBUG)
```

#### Log File Analysis

Look for these patterns in `translator.log`:

**Memory Issues:**
```
WARNING - MemoryLimitError: Memory limit exceeded: 520.3MB / 500MB
INFO - Forcing memory cleanup
INFO - Memory cleanup successful
```

**Rate Limiting:**
```
INFO - Rate limit stats: 15000 tokens used, 150 requests made, queue: 5, circuit breaker: CLOSED
WARNING - CircuitBreaker transitioning to OPEN after 10 failures
INFO - CircuitBreaker transitioning from HALF_OPEN to CLOSED
```

**Document Parsing:**
```
INFO - Selected parsing strategy: ModernParsingStrategy
WARNING - Parsing attempt 1 failed: XML structure corruption detected
INFO - Recovery actions taken: ['Applied structure fixes']
```

### Understanding Error Messages and Stack Traces

#### Common Error Patterns

**Memory Streaming Errors:**
```python
# Error pattern in logs:
# MemoryLimitError: Critical memory limit exceeded: 950.5MB / 1000MB
# StreamingError: Failed to load document segment: segment_2

# Diagnostic steps:
1. Check memory usage: current vs limit
2. Verify streaming is enabled
3. Reduce chunk size or increase memory limit
4. Check for memory leaks in processing
```

**Rate Limiting Errors:**
```python
# Error pattern in logs:
# RateLimitError: Rate limit timeout: needed 5000 tokens, have 245.2 tokens
# CircuitBreakerError: Circuit breaker is open, rejecting requests

# Diagnostic steps:
1. Check current rate limit settings vs API tier
2. Monitor circuit breaker state
3. Implement backoff strategies
4. Consider request prioritization
```

**Document Parsing Errors:**
```python
# Error pattern in logs:
# DocumentCorruptionError: Invalid DOCX file format: Bad zip file
# ValidationResult: health_status=CORRUPTED, confidence_score=0.3

# Diagnostic steps:
1. Enable robust parsing
2. Try different parsing strategies
3. Check document integrity
4. Use recovery mechanisms
```

### Performance Profiling Techniques

#### Memory Profiling
```python
import psutil
import time
from contextlib import contextmanager

@contextmanager
def memory_profiler(operation_name: str):
    """Profile memory usage during operations."""
    process = psutil.Process()
    start_memory = process.memory_info().rss
    peak_memory = start_memory
    
    print(f"🔍 Starting memory profiling for: {operation_name}")
    print(f"Initial memory: {start_memory / 1024 / 1024:.1f} MB")
    
    try:
        yield
    finally:
        end_memory = process.memory_info().rss
        peak_memory = max(peak_memory, end_memory)
        
        print(f"Final memory: {end_memory / 1024 / 1024:.1f} MB")
        print(f"Memory delta: {(end_memory - start_memory) / 1024 / 1024:.1f} MB")
        print(f"Peak memory: {peak_memory / 1024 / 1024:.1f} MB")

# Usage
with memory_profiler("Document Translation"):
    result = pipeline.run(input_path, output_path, glossary)
```

#### Performance Timing
```python
import time
from functools import wraps

def timing_decorator(func):
    """Decorator to measure execution time."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()
        try:
            result = func(*args, **kwargs)
            return result
        finally:
            end_time = time.time()
            duration = end_time - start_time
            print(f"⏱️  {func.__name__} took {duration:.2f} seconds")
    return wrapper

# Usage
@timing_decorator
def translate_document(doc_path):
    return pipeline.run(doc_path, output_path, glossary)
```

### API Usage Monitoring

#### Monitor API Costs and Usage
```python
def monitor_api_usage(translator):
    """Monitor and log API usage statistics."""
    stats = translator.get_rate_limit_stats()
    
    # Estimate costs (approximate - adjust based on current pricing)
    estimated_cost = (stats.tokens_used / 1000) * 0.002  # $0.002 per 1K tokens (example)
    
    print(f"📊 API Usage Statistics:")
    print(f"  Tokens used: {stats.tokens_used:,}")
    print(f"  Requests made: {stats.requests_made:,}")
    print(f"  Estimated cost: ${estimated_cost:.4f}")
    print(f"  Queue size: {stats.queue_size}")
    print(f"  Circuit breaker: {stats.circuit_breaker_state}")
    
    # Warning thresholds
    if stats.tokens_used > 50000:
        print("⚠️  High token usage - consider optimizing")
    
    if stats.queue_size > 100:
        print("⚠️  Large queue size - may indicate rate limiting issues")
```

#### Create Usage Reports
```python
import json
from datetime import datetime

def generate_usage_report(stats, document_info):
    """Generate a usage report for tracking."""
    report = {
        'timestamp': datetime.now().isoformat(),
        'document_name': document_info['name'],
        'document_size_mb': document_info['size_mb'],
        'processing_time_seconds': document_info['processing_time'],
        'api_stats': {
            'tokens_used': stats.tokens_used,
            'requests_made': stats.requests_made,
            'queue_size': stats.queue_size,
            'circuit_breaker_state': stats.circuit_breaker_state
        },
        'performance_metrics': {
            'tokens_per_second': stats.tokens_used / document_info['processing_time'],
            'mb_per_second': document_info['size_mb'] / document_info['processing_time']
        }
    }
    
    # Save report
    with open('usage_reports.jsonl', 'a') as f:
        f.write(json.dumps(report) + '\n')
    
    return report
```

---

## Troubleshooting Decision Tree

```
Document Translation Issue
├── API Error?
│   ├── Authentication → Check OPENAI_API_KEY
│   ├── Rate Limiting → Adjust TOKENS_PER_MINUTE, enable circuit breaker
│   └── Service Unavailable → Check circuit breaker, implement retry
├── Memory Error?
│   ├── Large Document → Enable streaming, reduce CHUNK_SIZE_MB
│   ├── Multiple Documents → Process sequentially, increase MAX_MEMORY_MB
│   └── System Limits → Reduce STREAM_THRESHOLD_MB, enable AUTO_CLEANUP
├── Parsing Error?
│   ├── Corrupted DOCX → Enable robust parsing, set TOLERANCE_LEVEL=permissive
│   ├── Complex Structure → Set PARSING_STRATEGY=auto, enable recovery
│   └── Unsupported Format → Check file extension, try PARSING_STRATEGY=fallback
├── Formatting Issues?
│   ├── Lost Formatting → Enable USE_SAFE_FORMATTING, preserve options
│   ├── Validation Failure → Disable VALIDATE_AFTER_CHANGE, enable fallback
│   └── Complex Layout → Set MAX_FORMATTING_ATTEMPTS=5, use proportional distribution
└── Performance Issues?
    ├── Slow Processing → Check streaming threshold, optimize rate limits
    ├── High Memory → Enable aggressive cleanup, reduce prefetch
    └── API Timeouts → Increase retry backoff, check circuit breaker settings
```

This comprehensive guide should help users leverage all advanced features of the translator program and troubleshoot common issues effectively. For additional support, users can also run the debug script to get automated diagnostics and recommendations.