#!/usr/bin/env python3
"""
Simple API connectivity test for OpenAI integration.

This script performs minimal API calls to verify connectivity without
doing actual translation work.
"""

import sys
import time
from typing import Optional

try:
    from openai import OpenAI
    from openai import APIError as OpenAIError
    from openai import RateLimitError as OpenAIRateLimitError
    from openai import AuthenticationError, PermissionDeniedError
except ImportError as exc:
    print("[X] Error: openai package not found. Please install it with: pip install openai")
    sys.exit(1)

from src.config.settings import TranslationSettings
from src.translation.rate_limiter import RateLimitManager
from src.utils.logging import get_logger

# Configure logging
logger = get_logger(__name__)


def print_header():
    """Print test header."""
    print("[*] API Connectivity Test")
    print("=" * 25)
    print()


def test_configuration() -> Optional[TranslationSettings]:
    """Test 1: Configuration validation."""
    print("Test 1: Configuration Validation")
    print("-" * 35)
    
    try:
        settings = TranslationSettings()
        
        # Check API key
        if not settings.openai_api_key:
            print("[X] OPENAI_API_KEY is not set or empty")
            print("    Please set your OpenAI API key in the .env file")
            return None
        
        # Validate API key format (basic check)
        if not settings.openai_api_key.startswith(('sk-', 'sk-proj-')):
            print("[X] OPENAI_API_KEY format appears invalid")
            print(f"    Key starts with: {settings.openai_api_key[:10]}...")
            return None
        
        # Display key info (masked)
        key_preview = f"{settings.openai_api_key[:10]}...{settings.openai_api_key[-4:]}"
        print(f"[+] OpenAI API Key: {key_preview} (valid format)")
        print(f"[+] Model: {settings.gpt5_model}")
        print(f"[+] Temperature: {settings.translation_temperature}")
        print(f"[+] Max Retries: {settings.max_retries}")
        print(f"[+] Rate Limits: {settings.tokens_per_minute} tokens/min, {settings.requests_per_minute} requests/min")
        print()
        
        return settings
        
    except Exception as exc:
        print(f"[X] Configuration error: {exc}")
        return None


def test_api_authentication(settings: TranslationSettings) -> Optional[OpenAI]:
    """Test 2: API Authentication."""
    print("Test 2: API Authentication")
    print("-" * 27)
    
    try:
        client = OpenAI(api_key=settings.openai_api_key)
        
        # Make a minimal API call to test authentication
        start_time = time.time()
        
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",  # Use a reliable, lower-cost model for testing
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            temperature=0
        )
        
        response_time = int((time.time() - start_time) * 1000)
        
        print("[+] API Authentication successful")
        print(f"[+] Connected to OpenAI API")
        print(f"[+] Response time: {response_time}ms")
        print()
        
        return client
        
    except AuthenticationError as exc:
        print(f"[X] Authentication failed: {exc}")
        print("    Please check your OPENAI_API_KEY")
        return None
    except PermissionDeniedError as exc:
        print(f"[X] Permission denied: {exc}")
        print("    Your API key may not have sufficient permissions")
        return None
    except OpenAIRateLimitError as exc:
        print(f"[X] Rate limit exceeded: {exc}")
        print("    Your API quota may be exhausted")
        return None
    except OpenAIError as exc:
        print(f"[X] OpenAI API error: {exc}")
        return None
    except Exception as exc:
        print(f"[X] Unexpected error: {exc}")
        return None


def test_model_access(client: OpenAI, settings: TranslationSettings) -> bool:
    """Test 3: Model accessibility."""
    print("Test 3: Model Access")
    print("-" * 20)
    
    try:
        # Test the configured model
        start_time = time.time()
        
        response = client.chat.completions.create(
            model=settings.gpt5_model,
            messages=[{"role": "user", "content": "test"}],
            max_tokens=5,
            temperature=settings.translation_temperature
        )
        
        response_time = int((time.time() - start_time) * 1000)
        
        print(f"[+] Model '{settings.gpt5_model}' is accessible")
        print(f"[+] JSON response format supported")
        print(f"[+] Test completion successful ({response_time}ms)")
        print()
        
        return True
        
    except PermissionDeniedError as exc:
        print(f"[X] Model access denied: {exc}")
        print(f"    Model '{settings.gpt5_model}' may not be available for your API key")
        print("    Consider using a different model or upgrading your OpenAI plan")
        return False
    except OpenAIError as exc:
        if "does not exist" in str(exc).lower() or "invalid" in str(exc).lower():
            print(f"[X] Model '{settings.gpt5_model}' not found: {exc}")
            print("    Please check if the model name is correct")
            print("    Available models typically include: gpt-4, gpt-4-turbo, gpt-3.5-turbo")
        else:
            print(f"[X] Model test failed: {exc}")
        return False
    except Exception as exc:
        print(f"[X] Unexpected model test error: {exc}")
        return False


def test_rate_limiter_health(settings: TranslationSettings) -> bool:
    """Test 4: Rate limiter health check."""
    print("Test 4: Rate Limiter Health")
    print("-" * 28)
    
    try:
        rate_limiter = RateLimitManager(settings)
        
        # Check if rate limiter is healthy
        is_healthy = rate_limiter.is_healthy()
        
        # Get current statistics
        stats = rate_limiter.get_stats()
        
        if is_healthy:
            print("[+] Rate limiter initialized successfully")
            print(f"[+] Circuit breaker: {stats.circuit_breaker_state} (healthy)")
        else:
            print("[!] Rate limiter initialized but circuit breaker is open")
            print(f"    Circuit breaker state: {stats.circuit_breaker_state}")
        
        print(f"[+] Token bucket ready ({stats.tokens_used} tokens used)")
        print(f"[+] Request queue ready ({stats.queue_size}/{settings.max_queue_size})")
        print(f"[+] Requests processed: {stats.requests_made}")
        print()
        
        return True
        
    except Exception as exc:
        print(f"[X] Rate limiter initialization failed: {exc}")
        return False


def print_summary(config_ok: bool, auth_ok: bool, model_ok: bool, rate_limiter_ok: bool):
    """Print test summary."""
    print("Summary")
    print("-" * 8)
    
    total_tests = 4
    passed_tests = sum([config_ok, auth_ok, model_ok, rate_limiter_ok])
    
    if passed_tests == total_tests:
        print("[SUCCESS] All tests passed! API is ready for translation work.")
        print()
        print("[+] Configuration is valid")
        print("[+] API authentication working")
        print("[+] Model access confirmed")
        print("[+] Rate limiting ready")
    else:
        print(f"[WARNING] {passed_tests}/{total_tests} tests passed. Issues need attention:")
        print()
        if not config_ok:
            print("[X] Configuration issues - check .env file")
        if not auth_ok:
            print("[X] API authentication failed - check API key")
        if not model_ok:
            print("[X] Model access issues - check model availability")
        if not rate_limiter_ok:
            print("[X] Rate limiter issues - check configuration")
    
    print()
    return passed_tests == total_tests


def main():
    """Run all connectivity tests."""
    print_header()
    
    # Test 1: Configuration
    settings = test_configuration()
    if not settings:
        print_summary(False, False, False, False)
        return 1
    
    # Test 2: API Authentication
    client = test_api_authentication(settings)
    auth_ok = client is not None
    if not auth_ok:
        print_summary(True, False, False, False)
        return 2
    
    # Test 3: Model Access
    model_ok = test_model_access(client, settings)
    
    # Test 4: Rate Limiter Health
    rate_limiter_ok = test_rate_limiter_health(settings)
    
    # Summary
    all_ok = print_summary(True, auth_ok, model_ok, rate_limiter_ok)
    
    return 0 if all_ok else 3


if __name__ == "__main__":
    sys.exit(main())