"""Error handling and memory monitoring for DOCX streaming operations."""

from __future__ import annotations

import gc
import os
import psutil
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from dataclasses import dataclass
from enum import Enum

from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class StreamingErrorType(str, Enum):
    """Types of streaming-related errors."""
    
    MEMORY_LIMIT_EXCEEDED = "memory_limit_exceeded"
    DOCUMENT_CORRUPTION = "document_corruption"
    SEGMENT_LOAD_FAILED = "segment_load_failed"
    ZIP_READ_ERROR = "zip_read_error"
    XML_PARSE_ERROR = "xml_parse_error"
    CLEANUP_FAILED = "cleanup_failed"
    TIMEOUT_ERROR = "timeout_error"


@dataclass
class MemoryUsageSnapshot:
    """Snapshot of memory usage at a specific point in time."""
    
    timestamp: float
    process_memory_mb: float
    system_memory_percent: float
    available_memory_mb: float
    streaming_memory_mb: float
    segment_count: int
    active_streams: int


class StreamingError(Exception):
    """Base exception for streaming-related errors."""
    
    def __init__(
        self, 
        message: str, 
        error_type: StreamingErrorType,
        file_path: Optional[Path] = None,
        segment_id: Optional[str] = None,
        memory_snapshot: Optional[MemoryUsageSnapshot] = None,
        original_error: Optional[Exception] = None
    ):
        super().__init__(message)
        self.error_type = error_type
        self.file_path = file_path
        self.segment_id = segment_id
        self.memory_snapshot = memory_snapshot
        self.original_error = original_error
        self.timestamp = time.time()
        
    def to_dict(self) -> Dict[str, Any]:
        """Convert error to dictionary for logging/reporting."""
        return {
            "message": str(self),
            "error_type": self.error_type.value,
            "file_path": str(self.file_path) if self.file_path else None,
            "segment_id": self.segment_id,
            "timestamp": self.timestamp,
            "memory_snapshot": self.memory_snapshot.__dict__ if self.memory_snapshot else None,
            "original_error": str(self.original_error) if self.original_error else None,
            "traceback": traceback.format_exc() if self.original_error else None
        }


class MemoryLimitError(StreamingError):
    """Raised when memory usage exceeds configured limits."""
    
    def __init__(
        self, 
        message: str = "Memory limit exceeded",
        current_usage_mb: Optional[float] = None,
        limit_mb: Optional[float] = None,
        **kwargs
    ):
        super().__init__(message, StreamingErrorType.MEMORY_LIMIT_EXCEEDED, **kwargs)
        self.current_usage_mb = current_usage_mb
        self.limit_mb = limit_mb


class DocumentCorruptionError(StreamingError):
    """Raised when document appears to be corrupted."""
    
    def __init__(self, message: str = "Document corruption detected", **kwargs):
        super().__init__(message, StreamingErrorType.DOCUMENT_CORRUPTION, **kwargs)


class SegmentLoadError(StreamingError):
    """Raised when a document segment fails to load."""
    
    def __init__(self, message: str = "Failed to load document segment", **kwargs):
        super().__init__(message, StreamingErrorType.SEGMENT_LOAD_FAILED, **kwargs)


class MemoryMonitoringService:
    """Service for monitoring memory usage and triggering alerts."""
    
    def __init__(
        self,
        max_memory_mb: int = 500,
        warning_threshold: float = 0.8,
        critical_threshold: float = 0.95,
        check_interval: float = 1.0
    ):
        self.max_memory_mb = max_memory_mb
        self.warning_threshold = warning_threshold
        self.critical_threshold = critical_threshold
        self.check_interval = check_interval
        
        self._snapshots: List[MemoryUsageSnapshot] = []
        self._max_snapshots = 100
        self._last_warning_time = 0
        self._warning_cooldown = 30.0  # 30 seconds between warnings
        
    def take_snapshot(
        self,
        streaming_memory_mb: float = 0,
        segment_count: int = 0,
        active_streams: int = 0
    ) -> MemoryUsageSnapshot:
        """Take a snapshot of current memory usage."""
        try:
            process = psutil.Process()
            process_memory = process.memory_info().rss / (1024 * 1024)  # Convert to MB
            system_memory = psutil.virtual_memory()
            
            snapshot = MemoryUsageSnapshot(
                timestamp=time.time(),
                process_memory_mb=process_memory,
                system_memory_percent=system_memory.percent,
                available_memory_mb=system_memory.available / (1024 * 1024),
                streaming_memory_mb=streaming_memory_mb,
                segment_count=segment_count,
                active_streams=active_streams
            )
            
            # Store snapshot (keep only recent ones)
            self._snapshots.append(snapshot)
            if len(self._snapshots) > self._max_snapshots:
                self._snapshots.pop(0)
                
            return snapshot
            
        except Exception as e:
            LOGGER.warning(f"Failed to take memory snapshot: {e}")
            # Return dummy snapshot
            return MemoryUsageSnapshot(
                timestamp=time.time(),
                process_memory_mb=0,
                system_memory_percent=0,
                available_memory_mb=0,
                streaming_memory_mb=streaming_memory_mb,
                segment_count=segment_count,
                active_streams=active_streams
            )
    
    def check_memory_limits(self, snapshot: MemoryUsageSnapshot) -> None:
        """Check if memory usage exceeds limits and take action."""
        total_usage = snapshot.process_memory_mb + snapshot.streaming_memory_mb
        usage_ratio = total_usage / self.max_memory_mb
        
        if usage_ratio >= self.critical_threshold:
            raise MemoryLimitError(
                f"Critical memory limit exceeded: {total_usage:.1f}MB / {self.max_memory_mb}MB",
                current_usage_mb=total_usage,
                limit_mb=self.max_memory_mb,
                memory_snapshot=snapshot
            )
        elif usage_ratio >= self.warning_threshold:
            current_time = time.time()
            if current_time - self._last_warning_time > self._warning_cooldown:
                LOGGER.warning(
                    f"Memory usage high: {total_usage:.1f}MB / {self.max_memory_mb}MB "
                    f"({usage_ratio:.1%})"
                )
                self._last_warning_time = current_time
                
    def get_memory_stats(self) -> Dict[str, Any]:
        """Get current memory statistics."""
        if not self._snapshots:
            return {"error": "No snapshots available"}
            
        latest = self._snapshots[-1]
        total_usage = latest.process_memory_mb + latest.streaming_memory_mb
        
        return {
            "current_usage_mb": total_usage,
            "limit_mb": self.max_memory_mb,
            "usage_ratio": total_usage / self.max_memory_mb,
            "process_memory_mb": latest.process_memory_mb,
            "streaming_memory_mb": latest.streaming_memory_mb,
            "system_memory_percent": latest.system_memory_percent,
            "active_streams": latest.active_streams,
            "segment_count": latest.segment_count,
            "snapshots_count": len(self._snapshots)
        }
        
    def force_cleanup(self) -> None:
        """Force garbage collection and memory cleanup."""
        LOGGER.info("Forcing memory cleanup")
        gc.collect()
        
        # Additional cleanup for specific objects
        try:
            # Try to clear any lingering references
            import sys
            if hasattr(sys, '_clear_type_cache'):
                sys._clear_type_cache()
        except Exception as e:
            LOGGER.debug(f"Additional cleanup failed: {e}")


@contextmanager
def error_handling_context(
    operation: str,
    file_path: Optional[Path] = None,
    segment_id: Optional[str] = None,
    memory_monitor: Optional[MemoryMonitoringService] = None
):
    """Context manager for comprehensive error handling."""
    start_time = time.time()
    memory_snapshot = None
    
    try:
        if memory_monitor:
            memory_snapshot = memory_monitor.take_snapshot()
            memory_monitor.check_memory_limits(memory_snapshot)
            
        LOGGER.debug(f"Starting operation: {operation}")
        yield
        
        duration = time.time() - start_time
        LOGGER.debug(f"Completed operation: {operation} in {duration:.2f}s")
        
    except StreamingError:
        # Re-raise streaming errors as-is
        raise
        
    except MemoryError as e:
        # Convert memory errors to streaming errors
        if memory_monitor:
            current_snapshot = memory_monitor.take_snapshot()
        else:
            current_snapshot = memory_snapshot
            
        raise MemoryLimitError(
            f"Memory error during {operation}: {str(e)}",
            memory_snapshot=current_snapshot,
            file_path=file_path,
            segment_id=segment_id,
            original_error=e
        )
        
    except Exception as e:
        # Convert other exceptions to streaming errors
        duration = time.time() - start_time
        LOGGER.error(f"Operation failed: {operation} after {duration:.2f}s - {str(e)}")
        
        # Determine error type based on exception
        error_type = StreamingErrorType.SEGMENT_LOAD_FAILED
        if "zip" in str(e).lower() or "archive" in str(e).lower():
            error_type = StreamingErrorType.ZIP_READ_ERROR
        elif "xml" in str(e).lower() or "parse" in str(e).lower():
            error_type = StreamingErrorType.XML_PARSE_ERROR
        elif "timeout" in str(e).lower():
            error_type = StreamingErrorType.TIMEOUT_ERROR
            
        raise StreamingError(
            f"Operation failed: {operation} - {str(e)}",
            error_type=error_type,
            file_path=file_path,
            segment_id=segment_id,
            memory_snapshot=memory_snapshot,
            original_error=e
        )


class RecoveryStrategy:
    """Defines recovery strategies for different types of errors."""
    
    @staticmethod
    def handle_memory_limit_error(
        error: MemoryLimitError,
        memory_monitor: Optional[MemoryMonitoringService] = None
    ) -> bool:
        """Handle memory limit errors by attempting cleanup."""
        LOGGER.warning(f"Handling memory limit error: {error}")
        
        try:
            if memory_monitor:
                memory_monitor.force_cleanup()
            else:
                gc.collect()
                
            # Wait a bit for cleanup to take effect
            time.sleep(1.0)
            
            return True
            
        except Exception as cleanup_error:
            LOGGER.error(f"Recovery cleanup failed: {cleanup_error}")
            return False
            
    @staticmethod
    def handle_segment_load_error(error: SegmentLoadError) -> bool:
        """Handle segment load errors by attempting retry with backoff."""
        LOGGER.warning(f"Handling segment load error: {error}")
        
        # Simple retry strategy - could be made more sophisticated
        time.sleep(0.5)  # Brief wait before retry
        return True
        
    @staticmethod
    def should_fallback_to_legacy(error: StreamingError) -> bool:
        """Determine if we should fallback to legacy loading."""
        fallback_errors = {
            StreamingErrorType.DOCUMENT_CORRUPTION,
            StreamingErrorType.ZIP_READ_ERROR,
            StreamingErrorType.XML_PARSE_ERROR
        }
        
        return error.error_type in fallback_errors


__all__ = [
    "StreamingError",
    "MemoryLimitError", 
    "DocumentCorruptionError",
    "SegmentLoadError",
    "StreamingErrorType",
    "MemoryMonitoringService",
    "MemoryUsageSnapshot",
    "error_handling_context",
    "RecoveryStrategy"
]