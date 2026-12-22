"""Comprehensive rate limiting solution for OpenAI API requests."""

from __future__ import annotations

import asyncio
import enum
import heapq
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Protocol, Tuple
from queue import Queue, Empty, Full

from src.config import TranslationSettings
from src.utils.logging import get_logger

logger = get_logger(__name__)


class Priority(enum.IntEnum):
    """Request priority levels for intelligent queuing."""
    LOW = 3
    NORMAL = 2
    HIGH = 1
    CRITICAL = 0


class RateLimitError(Exception):
    """Raised when rate limit is exceeded and request cannot be processed."""
    pass


class CircuitBreakerError(Exception):
    """Raised when circuit breaker is open and requests are being rejected."""
    pass


class QueueFullError(Exception):
    """Raised when request queue is full and cannot accept more requests."""
    pass


@dataclass
class RateLimitStats:
    """Statistics for rate limiting monitoring."""
    tokens_used: int = 0
    requests_made: int = 0
    tokens_remaining: int = 0
    requests_remaining: int = 0
    queue_size: int = 0
    circuit_breaker_state: str = "CLOSED"
    last_reset_time: float = field(default_factory=time.time)


class RequestProtocol(Protocol):
    """Protocol for rate-limited requests."""
    
    def estimate_tokens(self) -> int:
        """Estimate the number of tokens this request will consume."""
        ...
        
    def get_priority(self) -> Priority:
        """Get the priority level for this request."""
        ...


@dataclass
class PriorityRequest:
    """A request with priority information for queuing."""
    priority: Priority
    request_func: Callable[[], Any]
    token_estimate: int
    chunk_id: str
    timestamp: float = field(default_factory=time.time)
    
    def __lt__(self, other: PriorityRequest) -> bool:
        """Compare requests by priority, then timestamp."""
        if self.priority != other.priority:
            return self.priority < other.priority
        return self.timestamp < other.timestamp


class TokenBucketLimiter:
    """Token bucket rate limiter with automatic replenishment."""
    
    def __init__(self, tokens_per_minute: int, requests_per_minute: int):
        self.tokens_per_minute = tokens_per_minute
        self.requests_per_minute = requests_per_minute
        
        # Token bucket for token-based limiting
        self.token_bucket = float(tokens_per_minute)
        self.max_tokens = float(tokens_per_minute)
        self.token_refill_rate = tokens_per_minute / 60.0  # tokens per second
        
        # Request bucket for request-based limiting
        self.request_bucket = float(requests_per_minute)
        self.max_requests = float(requests_per_minute)
        self.request_refill_rate = requests_per_minute / 60.0  # requests per second
        
        self.last_refill = time.time()
        self.lock = threading.RLock()
        
        logger.info(
            "Initialized TokenBucketLimiter: %d TPM, %d RPM",
            tokens_per_minute, requests_per_minute
        )
    
    def _refill_buckets(self) -> None:
        """Refill both token and request buckets based on elapsed time."""
        now = time.time()
        elapsed = now - self.last_refill
        
        if elapsed > 0:
            # Refill token bucket
            tokens_to_add = elapsed * self.token_refill_rate
            self.token_bucket = min(self.max_tokens, self.token_bucket + tokens_to_add)
            
            # Refill request bucket
            requests_to_add = elapsed * self.request_refill_rate
            self.request_bucket = min(self.max_requests, self.request_bucket + requests_to_add)
            
            self.last_refill = now
    
    def can_consume(self, tokens: int) -> bool:
        """Check if we can consume the specified tokens and one request."""
        with self.lock:
            self._refill_buckets()
            return self.token_bucket >= tokens and self.request_bucket >= 1
    
    def consume(self, tokens: int, blocking: bool = True, timeout: Optional[float] = None) -> bool:
        """
        Consume tokens and one request from the buckets.
        
        Args:
            tokens: Number of tokens to consume
            blocking: Whether to block if resources not available
            timeout: Maximum time to wait if blocking
            
        Returns:
            True if resources were consumed, False if not available and non-blocking
            
        Raises:
            RateLimitError: If resources not available and blocking with timeout exceeded
        """
        start_time = time.time()
        
        while True:
            with self.lock:
                self._refill_buckets()
                
                if self.token_bucket >= tokens and self.request_bucket >= 1:
                    self.token_bucket -= tokens
                    self.request_bucket -= 1
                    return True
                
                if not blocking:
                    return False
                
                if timeout and (time.time() - start_time) >= timeout:
                    raise RateLimitError(
                        f"Rate limit timeout: needed {tokens} tokens, "
                        f"have {self.token_bucket:.1f} tokens and {self.request_bucket:.1f} requests"
                    )
            
            # Sleep briefly before retrying
            time.sleep(0.1)
    
    def get_stats(self) -> Tuple[float, float]:
        """Get current bucket levels."""
        with self.lock:
            self._refill_buckets()
            return self.token_bucket, self.request_bucket


class CircuitBreakerState(enum.Enum):
    """Circuit breaker states."""
    CLOSED = "CLOSED"      # Normal operation
    OPEN = "OPEN"          # Failing, rejecting requests
    HALF_OPEN = "HALF_OPEN"  # Testing if service recovered


class CircuitBreaker:
    """Circuit breaker pattern implementation for API failure protection."""
    
    def __init__(self, failure_threshold: int, timeout_seconds: int):
        self.failure_threshold = failure_threshold
        self.timeout_seconds = timeout_seconds
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = CircuitBreakerState.CLOSED
        self.lock = threading.RLock()
        
        logger.info(
            "Initialized CircuitBreaker: threshold=%d, timeout=%ds",
            failure_threshold, timeout_seconds
        )
    
    def _should_attempt_reset(self) -> bool:
        """Check if we should attempt to reset from OPEN to HALF_OPEN."""
        return (self.state == CircuitBreakerState.OPEN and
                time.time() - self.last_failure_time >= self.timeout_seconds)
    
    def can_execute(self) -> bool:
        """Check if a request can be executed."""
        with self.lock:
            if self.state == CircuitBreakerState.CLOSED:
                return True
            elif self.state == CircuitBreakerState.OPEN:
                if self._should_attempt_reset():
                    self.state = CircuitBreakerState.HALF_OPEN
                    logger.info("CircuitBreaker transitioning from OPEN to HALF_OPEN")
                    return True
                return False
            else:  # HALF_OPEN
                return True
    
    def record_success(self) -> None:
        """Record a successful request."""
        with self.lock:
            if self.state == CircuitBreakerState.HALF_OPEN:
                self.state = CircuitBreakerState.CLOSED
                logger.info("CircuitBreaker transitioning from HALF_OPEN to CLOSED")
            self.failure_count = 0
    
    def record_failure(self) -> None:
        """Record a failed request."""
        with self.lock:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if (self.state in (CircuitBreakerState.CLOSED, CircuitBreakerState.HALF_OPEN) and
                self.failure_count >= self.failure_threshold):
                self.state = CircuitBreakerState.OPEN
                logger.warning(
                    "CircuitBreaker transitioning to OPEN after %d failures",
                    self.failure_count
                )
    
    def get_state(self) -> CircuitBreakerState:
        """Get current circuit breaker state."""
        with self.lock:
            return self.state


class PriorityRequestQueue:
    """Priority-based request queue with backpressure handling."""
    
    def __init__(self, max_size: int):
        self.max_size = max_size
        self.queue: list[PriorityRequest] = []
        self.lock = threading.RLock()
        self.not_empty = threading.Condition(self.lock)
        self.request_ids = set()  # For deduplication
        
        logger.info("Initialized PriorityRequestQueue with max_size=%d", max_size)
    
    def put(self, request: PriorityRequest, block: bool = True, timeout: Optional[float] = None) -> bool:
        """
        Add a request to the queue.
        
        Args:
            request: The priority request to add
            block: Whether to block if queue is full
            timeout: Maximum time to wait if blocking
            
        Returns:
            True if request was added, False if queue full and non-blocking
            
        Raises:
            QueueFullError: If queue is full and blocking with timeout exceeded
        """
        start_time = time.time()
        
        with self.not_empty:
            while len(self.queue) >= self.max_size:
                if not block:
                    return False
                
                if timeout and (time.time() - start_time) >= timeout:
                    raise QueueFullError("Request queue is full and timeout exceeded")
                
                # Remove lowest priority (highest value) request to make room
                if self.queue:
                    removed = heapq.nlargest(1, self.queue)[0]
                    self.queue.remove(removed)
                    self.request_ids.discard(removed.chunk_id)
                    logger.warning(
                        "Dropped low priority request %s to make room",
                        removed.chunk_id
                    )
                    break
            
            # Check for duplicate requests
            if request.chunk_id in self.request_ids:
                logger.debug("Ignoring duplicate request for chunk %s", request.chunk_id)
                return True
            
            heapq.heappush(self.queue, request)
            self.request_ids.add(request.chunk_id)
            self.not_empty.notify()
            return True
    
    def get(self, block: bool = True, timeout: Optional[float] = None) -> Optional[PriorityRequest]:
        """
        Get the highest priority request from the queue.
        
        Args:
            block: Whether to block if queue is empty
            timeout: Maximum time to wait if blocking
            
        Returns:
            The highest priority request, or None if empty and non-blocking
        """
        with self.not_empty:
            while not self.queue:
                if not block:
                    return None
                
                if not self.not_empty.wait(timeout):
                    return None
            
            request = heapq.heappop(self.queue)
            self.request_ids.discard(request.chunk_id)
            return request
    
    def size(self) -> int:
        """Get current queue size."""
        with self.lock:
            return len(self.queue)
    
    def is_empty(self) -> bool:
        """Check if queue is empty."""
        with self.lock:
            return len(self.queue) == 0
    
    def clear(self) -> None:
        """Clear all requests from the queue."""
        with self.not_empty:
            self.queue.clear()
            self.request_ids.clear()
            logger.info("Cleared request queue")


class RateLimitManager:
    """
    Main orchestrator for multi-tier rate limiting with intelligent queuing.
    
    Combines token bucket limiting, request queuing, and circuit breaker patterns
    to provide comprehensive API rate limit management.
    """
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
        
        # Initialize components
        self.token_limiter = TokenBucketLimiter(
            self.settings.tokens_per_minute,
            self.settings.requests_per_minute
        )
        
        self.request_queue = PriorityRequestQueue(self.settings.max_queue_size)
        
        self.circuit_breaker = None
        if self.settings.circuit_breaker_enabled:
            self.circuit_breaker = CircuitBreaker(
                self.settings.circuit_breaker_failure_threshold,
                self.settings.circuit_breaker_timeout_seconds
            )
        
        self.stats = RateLimitStats()
        self.lock = threading.RLock()
        
        logger.info("Initialized RateLimitManager with rate limiting enabled")
    
    def execute_request(
        self,
        request_func: Callable[[], Any],
        token_estimate: int,
        chunk_id: str,
        priority: Priority = Priority.NORMAL,
        timeout: Optional[float] = None
    ) -> Any:
        """
        Execute a request with full rate limiting protection.
        
        Args:
            request_func: Function that makes the API request
            token_estimate: Estimated tokens for this request
            chunk_id: Unique identifier for the request
            priority: Request priority level
            timeout: Maximum time to wait for execution
            
        Returns:
            The result of the request function
            
        Raises:
            CircuitBreakerError: If circuit breaker is open
            RateLimitError: If rate limits cannot be satisfied
            QueueFullError: If request queue is full
        """
        # Check circuit breaker
        if self.circuit_breaker and not self.circuit_breaker.can_execute():
            raise CircuitBreakerError("Circuit breaker is open, rejecting requests")
        
        # Try immediate execution if resources available
        if self.token_limiter.can_consume(token_estimate):
            try:
                if self.token_limiter.consume(token_estimate, blocking=False):
                    result = self._execute_with_monitoring(request_func, token_estimate, chunk_id)
                    return result
            except Exception as exc:
                # For API failures, don't queue - let translator handle retries
                if self.circuit_breaker:
                    self.circuit_breaker.record_failure()
                raise
        
        # If resources not available, wait briefly then try to consume with blocking
        try:
            if self.token_limiter.consume(token_estimate, blocking=True, timeout=timeout):
                result = self._execute_with_monitoring(request_func, token_estimate, chunk_id)
                return result
            else:
                raise RateLimitError(f"Could not acquire resources for request {chunk_id}")
        except Exception as exc:
            # For API failures, don't queue - let translator handle retries
            if self.circuit_breaker:
                self.circuit_breaker.record_failure()
            raise
    
    def _execute_with_monitoring(self, request_func: Callable[[], Any], token_estimate: int, chunk_id: str) -> Any:
        """Execute request with monitoring and circuit breaker updates."""
        try:
            result = request_func()
            
            # Record success
            if self.circuit_breaker:
                self.circuit_breaker.record_success()
            
            with self.lock:
                self.stats.tokens_used += token_estimate
                self.stats.requests_made += 1
            
            logger.debug("Successfully executed request for chunk %s", chunk_id)
            return result
            
        except Exception as exc:
            # Record failure
            if self.circuit_breaker:
                self.circuit_breaker.record_failure()
            
            logger.error("Request failed for chunk %s: %s", chunk_id, exc)
            raise
    
    def _process_queue_until_request(self, target_chunk_id: str, timeout: Optional[float] = None) -> Any:
        """Process queue until we find and execute the target request."""
        start_time = time.time()
        processed_requests = []
        
        try:
            while True:
                if timeout and (time.time() - start_time) >= timeout:
                    raise RateLimitError(f"Timeout waiting for request {target_chunk_id}")
                
                request = self.request_queue.get(block=True, timeout=1.0)
                if not request:
                    continue
                
                # Wait for rate limit availability
                try:
                    self.token_limiter.consume(request.token_estimate, blocking=True, timeout=5.0)
                    result = self._execute_with_monitoring(
                        request.request_func,
                        request.token_estimate,
                        request.chunk_id
                    )
                    
                    if request.chunk_id == target_chunk_id:
                        # Re-queue other processed requests
                        for other_request in processed_requests:
                            self.request_queue.put(other_request, block=False)
                        return result
                    else:
                        # Store result for later (in real implementation, you'd need a result store)
                        processed_requests.append(request)
                        
                except Exception as exc:
                    logger.error("Failed to process queued request %s: %s", request.chunk_id, exc)
                    if request.chunk_id == target_chunk_id:
                        raise
                    
        except Exception:
            # Re-queue any unprocessed requests
            for request in processed_requests:
                self.request_queue.put(request, block=False)
            raise
    
    def get_stats(self) -> RateLimitStats:
        """Get current rate limiting statistics."""
        with self.lock:
            tokens_remaining, requests_remaining = self.token_limiter.get_stats()
            
            self.stats.tokens_remaining = int(tokens_remaining)
            self.stats.requests_remaining = int(requests_remaining)
            self.stats.queue_size = self.request_queue.size()
            
            if self.circuit_breaker:
                self.stats.circuit_breaker_state = self.circuit_breaker.get_state().value
            
            return self.stats
    
    def clear_queue(self) -> None:
        """Clear the request queue."""
        self.request_queue.clear()
    
    def is_healthy(self) -> bool:
        """Check if the rate limiter is in a healthy state."""
        if self.circuit_breaker:
            return self.circuit_breaker.get_state() != CircuitBreakerState.OPEN
        return True