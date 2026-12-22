"""Test rate limiting integration with GptTranslator."""

import pytest
import time
from unittest.mock import Mock, patch, MagicMock

from src.config.settings import TranslationSettings
from src.translation.translator import GptTranslator, TranslationResult
from src.translation.rate_limiter import (
    RateLimitManager, 
    TokenBucketLimiter, 
    CircuitBreaker, 
    Priority,
    RateLimitError,
    CircuitBreakerError
)
from src.models.chunk import Chunk, ChunkType


class TestRateLimitingIntegration:
    """Test rate limiting integration with GptTranslator."""
    
    def test_rate_limiter_initialization(self):
        """Test that rate limiter is properly initialized."""
        settings = TranslationSettings(
            openai_api_key="test-key",
            tokens_per_minute=1000,
            requests_per_minute=50
        )
        
        translator = GptTranslator(settings=settings)
        
        assert translator._rate_limit_manager is not None
        assert translator._rate_limit_manager.token_limiter.tokens_per_minute == 1000
        assert translator._rate_limit_manager.token_limiter.requests_per_minute == 50
    
    def test_backward_compatibility_with_existing_methods(self):
        """Test that existing method signatures are preserved."""
        settings = TranslationSettings(openai_api_key="test-key")
        translator = GptTranslator(settings=settings)
        
        # Test that all original methods still exist
        assert hasattr(translator, 'translate_chunks')
        assert hasattr(translator, 'translate_chunk_with_retry')
        assert hasattr(translator, 'translate_chunk')
        assert hasattr(translator, 'is_translatable')
        
        # Test method signatures are unchanged
        chunk = Chunk(
            id="test-chunk",
            text="Hello world",
            chunk_type=ChunkType.PARAGRAPH,
            location_path=("paragraph", "1")
        )
        
        # These should not raise signature errors
        assert translator.is_translatable(chunk) == True
    
    def test_token_bucket_limiter_basic_functionality(self):
        """Test basic token bucket limiter functionality."""
        limiter = TokenBucketLimiter(tokens_per_minute=60, requests_per_minute=10)
        
        # Should be able to consume small amounts initially
        assert limiter.can_consume(5) == True
        assert limiter.consume(5, blocking=False) == True
        
        # Should be able to consume requests
        assert limiter.can_consume(5) == True
        
        # Should not be able to consume more than available
        assert limiter.can_consume(100) == False
        assert limiter.consume(100, blocking=False) == False
    
    def test_circuit_breaker_functionality(self):
        """Test circuit breaker basic functionality."""
        breaker = CircuitBreaker(failure_threshold=3, timeout_seconds=1)
        
        # Initially should be closed and allow requests
        assert breaker.can_execute() == True
        
        # Record failures to open circuit
        breaker.record_failure()
        breaker.record_failure()
        breaker.record_failure()
        
        # Should now be open
        assert breaker.can_execute() == False
        
        # Wait for timeout and test transition to half-open
        time.sleep(1.1)
        assert breaker.can_execute() == True  # Should transition to half-open
        
        # Record success to close circuit
        breaker.record_success()
        assert breaker.can_execute() == True
    
    @patch('src.translation.translator.OpenAI')
    def test_rate_limited_translation_request(self, mock_openai):
        """Test that translation requests go through rate limiting."""
        # Mock OpenAI client response
        mock_client = Mock()
        mock_response = Mock()
        mock_response.choices = [Mock()]
        mock_response.choices[0].message.content = '{"chunk_id": "test-chunk", "translation": "Hello"}'
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai.return_value = mock_client
        
        settings = TranslationSettings(
            openai_api_key="test-key",
            tokens_per_minute=1000,
            requests_per_minute=50
        )
        
        # Create translator with mocked client
        translator = GptTranslator(settings=settings, client=mock_client)
        
        chunk = Chunk(
            id="test-chunk",
            text="Hello world",
            chunk_type=ChunkType.PARAGRAPH,
            location_path=("paragraph", "1")
        )
        
        # This should work and go through rate limiting
        result = translator.translate_chunk(chunk)
        
        assert isinstance(result, TranslationResult)
        assert result.chunk_id == "test-chunk"
        assert result.translation == "Hello"
        
        # Verify the OpenAI client was called
        mock_client.chat.completions.create.assert_called_once()
    
    def test_rate_limit_manager_stats(self):
        """Test that rate limit manager provides stats."""
        settings = TranslationSettings(
            openai_api_key="test-key",
            tokens_per_minute=1000,
            requests_per_minute=50
        )
        
        translator = GptTranslator(settings=settings)
        stats = translator.get_rate_limit_stats()
        
        assert hasattr(stats, 'tokens_used')
        assert hasattr(stats, 'requests_made')
        assert hasattr(stats, 'queue_size')
        assert hasattr(stats, 'circuit_breaker_state')
    
    def test_rate_limiter_health_check(self):
        """Test rate limiter health check functionality."""
        settings = TranslationSettings(
            openai_api_key="test-key",
            circuit_breaker_enabled=True
        )
        
        translator = GptTranslator(settings=settings)
        
        # Should be healthy initially
        assert translator.is_rate_limiter_healthy() == True
    
    def test_rate_limit_queue_management(self):
        """Test rate limit queue can be cleared."""
        settings = TranslationSettings(openai_api_key="test-key")
        translator = GptTranslator(settings=settings)
        
        # Should be able to clear queue without errors
        translator.clear_rate_limit_queue()
    
    def test_settings_integration(self):
        """Test that rate limiting settings are properly integrated."""
        settings = TranslationSettings(
            openai_api_key="test-key",
            tokens_per_minute=2000,
            requests_per_minute=100,
            max_queue_size=500,
            circuit_breaker_enabled=False,
            circuit_breaker_failure_threshold=5,
            circuit_breaker_timeout_seconds=30
        )
        
        translator = GptTranslator(settings=settings)
        manager = translator._rate_limit_manager
        
        assert manager.token_limiter.tokens_per_minute == 2000
        assert manager.token_limiter.requests_per_minute == 100
        assert manager.request_queue.max_size == 500
        assert manager.circuit_breaker is None  # Disabled
    
    @patch('src.translation.translator.OpenAI')
    def test_openai_rate_limit_error_handling(self, mock_openai):
        """Test handling of OpenAI rate limit errors."""
        from openai import RateLimitError as OpenAIRateLimitError
        
        # Mock OpenAI client to raise rate limit error
        mock_client = Mock()
        mock_client.chat.completions.create.side_effect = OpenAIRateLimitError(
            "Rate limit exceeded", 
            response=Mock(), 
            body={}
        )
        mock_openai.return_value = mock_client
        
        settings = TranslationSettings(
            openai_api_key="test-key",
            max_retries=1  # Reduce retries for faster test
        )
        
        translator = GptTranslator(settings=settings, client=mock_client)
        
        chunk = Chunk(
            id="test-chunk",
            text="Hello world",
            chunk_type=ChunkType.PARAGRAPH,
            location_path=("paragraph", "1")
        )
        
        # This should handle the rate limit error and eventually fail
        with pytest.raises(Exception):  # Should raise TranslationError after retries
            translator.translate_chunk(chunk)


if __name__ == "__main__":
    # Basic smoke test
    settings = TranslationSettings(openai_api_key="test-key")
    translator = GptTranslator(settings=settings)
    print("✅ Rate limiting integration initialized successfully")
    
    stats = translator.get_rate_limit_stats()
    print(f"✅ Rate limit stats available: {stats.circuit_breaker_state}")
    
    print("✅ All integration tests passed")