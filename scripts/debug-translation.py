#!/usr/bin/env python3
"""
Debug script for troubleshooting translation issues.
This script helps developers diagnose common problems with the translation pipeline.
"""

import argparse
import sys
import traceback
from pathlib import Path
from typing import Optional

# Add src to path for development
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

try:
    from src.config.settings import TranslationSettings
    from src.chunking.docx_chunker import DocxChunker
    from src.io.docx_loader import DocxLoader
    from src.io.robust_docx_loader import RobustDocxLoader
    from src.io.streaming_docx_loader import StreamingDocxLoader
    from src.translation.translator import GptTranslator
    from src.translation.rate_limiter import RateLimitManager
    from docx import Document
    import psutil
    import os
except ImportError as e:
    print(f"[ERROR] Import error: {e}")
    print("Make sure you're running this from the project root and dependencies are installed:")
    print("  poetry install")
    print("  poetry shell")
    sys.exit(1)


def check_environment():
    """Check the development environment setup."""
    print("[CHECK] Environment Check")
    print("=" * 50)
    
    # Python version
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print(f"Python version: {python_version}")
    
    # Memory info
    memory = psutil.virtual_memory()
    print(f"Available memory: {memory.available / 1024 / 1024:.0f} MB")
    print(f"Total memory: {memory.total / 1024 / 1024:.0f} MB")
    
    # Check environment variables
    api_key = os.getenv('OPENAI_API_KEY')
    if api_key:
        print(f"OpenAI API key: {'*' * 20}{api_key[-8:]}")
    else:
        print("[WARNING]  OpenAI API key: Not set")
    
    # Check .env file
    env_file = Path('.env')
    if env_file.exists():
        print(f"[OK] .env file: Found ({env_file.stat().st_size} bytes)")
    else:
        print("[WARNING]  .env file: Not found")
    
    print()


def check_configuration():
    """Check translation configuration."""
    print("[CONFIG]  Configuration Check")
    print("=" * 50)
    
    try:
        settings = TranslationSettings()
        print(f"[OK] Configuration loaded successfully")
        print(f"Model: {settings.gpt5_model}")
        print(f"Temperature: {settings.translation_temperature}")
        print(f"Max retries: {settings.max_retries}")
        print(f"Streaming enabled: {settings.enable_streaming}")
        print(f"Tokens per minute: {settings.tokens_per_minute}")
        print(f"Requests per minute: {settings.requests_per_minute}")
        print(f"Robust parsing: {settings.enable_robust_parsing}")
        print(f"Safe formatting: {settings.use_safe_formatting}")
        print(f"Input file (from env): {settings.input_file or 'Not set'}")
        print(f"Output file (from env): {settings.output_file or 'Not set'}")
        return settings
    except Exception as e:
        print(f"[ERROR] Configuration error: {e}")
        traceback.print_exc()
        return None


def check_document_loading(file_path: Path):
    """Test document loading with different strategies."""
    print(f"[DOCX] Document Loading Check: {file_path.name}")
    print("=" * 50)
    
    if not file_path.exists():
        print(f"[ERROR] File not found: {file_path}")
        return None
    
    file_size = file_path.stat().st_size
    print(f"File size: {file_size / 1024 / 1024:.2f} MB")
    
    # Test basic loading
    try:
        loader = DocxLoader()
        doc = loader.load_document(file_path)
        print(f"[OK] Basic loading: Success ({len(doc.paragraphs)} paragraphs)")
    except Exception as e:
        print(f"[ERROR] Basic loading failed: {e}")
    
    # Test robust loading
    try:
        robust_loader = RobustDocxLoader()
        result = robust_loader.load_document_safe(file_path)
        print(f"[OK] Robust loading: Success (health: {result.metadata.document_health})")
    except Exception as e:
        print(f"[ERROR] Robust loading failed: {e}")
    
    # Test streaming decision
    try:
        streaming_loader = StreamingDocxLoader()
        should_stream = streaming_loader.should_use_streaming(file_path)
        print(f"[STATS] Streaming recommended: {should_stream}")
    except Exception as e:
        print(f"[WARNING]  Streaming check failed: {e}")
    
    print()
    return Document(str(file_path))


def check_chunking(document):
    """Test document chunking."""
    print("[CHUNK]  Chunking Check")
    print("=" * 50)
    
    try:
        chunker = DocxChunker()
        chunks = chunker.extract_chunks(document)
        print(f"[OK] Chunking successful: {len(chunks)} chunks created")
        
        # Analyze chunk types
        chunk_types = {}
        translatable_count = 0
        
        for chunk in chunks:
            chunk_type = chunk.chunk_type.value
            chunk_types[chunk_type] = chunk_types.get(chunk_type, 0) + 1
            
            if chunk.metadata.get('translatable', True):
                translatable_count += 1
        
        print(f"Translatable chunks: {translatable_count}/{len(chunks)}")
        print("Chunk types:")
        for chunk_type, count in chunk_types.items():
            print(f"  {chunk_type}: {count}")
            
        # Show sample chunks
        print("\nSample chunks:")
        for i, chunk in enumerate(chunks[:3]):
            text_preview = chunk.text[:50] + "..." if len(chunk.text) > 50 else chunk.text
            print(f"  {i+1}. [{chunk.chunk_type.value}] {text_preview}")
        
        return chunks
        
    except Exception as e:
        print(f"[ERROR] Chunking failed: {e}")
        traceback.print_exc()
        return []


def check_rate_limiting(settings):
    """Test rate limiting setup."""
    print("[RATE_LIMIT] Rate Limiting Check")
    print("=" * 50)
    
    try:
        rate_manager = RateLimitManager(settings)
        print("[OK] Rate limiter created successfully")
        
        # Test token consumption
        can_consume = rate_manager.token_limiter.can_consume(100)
        print(f"Can consume 100 tokens: {can_consume}")
        
        if can_consume:
            consumed = rate_manager.token_limiter.consume(10, blocking=False)
            print(f"Consumed 10 tokens: {consumed}")
        
        # Check circuit breaker
        if rate_manager.circuit_breaker:
            can_execute = rate_manager.circuit_breaker.can_execute()
            print(f"Circuit breaker allows execution: {can_execute}")
        else:
            print("Circuit breaker: Disabled")
            
    except Exception as e:
        print(f"[ERROR] Rate limiting check failed: {e}")
        traceback.print_exc()
    
    print()


def check_translation_service(settings, test_chunk=None):
    """Test translation service setup (without making real API calls)."""
    print("[TRANSLATION] Translation Service Check")
    print("=" * 50)
    
    try:
        # Create translator (but don't make real calls)
        translator = GptTranslator(settings=settings)
        print("[OK] Translator created successfully")
        
        # Check health
        is_healthy = translator.is_rate_limiter_healthy()
        print(f"Rate limiter healthy: {is_healthy}")
        
        # Get stats
        stats = translator.get_rate_limit_stats()
        print(f"Tokens used: {stats.tokens_used}")
        print(f"Requests made: {stats.requests_made}")
        print(f"Queue size: {stats.queue_size}")
        print(f"Circuit breaker state: {stats.circuit_breaker_state}")
        
        if test_chunk and settings.openai_api_key:
            print("\n[TEST] Testing with sample chunk (this will use API credits)...")
            from src.models.chunk import Chunk, ChunkType
            
            sample_chunk = Chunk(
                id="test.chunk",
                text="Hello, world!",
                chunk_type=ChunkType.PARAGRAPH,
                location_path=("test", "chunk"),
            )
            
            try:
                result = translator.translate_chunks([sample_chunk])
                print(f"[OK] Sample translation successful: {result}")
            except Exception as e:
                print(f"[WARNING]  Sample translation failed: {e}")
        
    except Exception as e:
        print(f"[ERROR] Translation service check failed: {e}")
        traceback.print_exc()
    
    print()


def main():
    """Main debug function."""
    parser = argparse.ArgumentParser(description="Debug translation issues")
    parser.add_argument('--file', type=Path, help='DOCX file to analyze')
    parser.add_argument('--test-api', action='store_true', help='Test API with sample chunk (uses credits)')
    parser.add_argument('--skip-chunking', action='store_true', help='Skip chunking test')
    
    args = parser.parse_args()
    
    print("[DEBUG] Translation Debug Tool")
    print("=" * 50)
    print()
    
    # Environment check
    check_environment()
    
    # Configuration check
    settings = check_configuration()
    if not settings:
        print("Cannot continue without valid configuration")
        return
    
    print()
    
    # Document loading check
    document = None
    input_file_path = None
    
    if args.file:
        input_file_path = args.file
        print(f"[FILE] Using input file from command line: {input_file_path}")
    elif settings.input_file:
        input_file_path = Path(settings.input_file)
        print(f"[FILE] Using input file from environment: {input_file_path}")
    else:
        print("[INFO]  No input file specified (use --file argument or set INPUT_FILE in .env)")
        print("   Skipping document-specific checks...")
        
    if input_file_path:
        document = check_document_loading(input_file_path)
    
    # Chunking check
    chunks = []
    if document and not args.skip_chunking:
        chunks = check_chunking(document)
    
    # Rate limiting check
    check_rate_limiting(settings)
    
    # Translation service check
    test_chunk = chunks[0] if chunks else None
    check_translation_service(settings, test_chunk if args.test_api else None)
    
    print("[COMPLETE] Debug check complete!")
    print()
    print("Common solutions:")
    print("- For API errors: Check your OPENAI_API_KEY in .env file")
    print("- For memory issues: Enable streaming with ENABLE_STREAMING=true")
    print("- For rate limits: Adjust TOKENS_PER_MINUTE and REQUESTS_PER_MINUTE")
    print("- For document errors: Try ENABLE_ROBUST_PARSING=true")


if __name__ == "__main__":
    main()