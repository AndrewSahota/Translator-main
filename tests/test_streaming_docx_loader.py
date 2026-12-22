"""Tests for the memory streaming DOCX loader implementation."""

import tempfile
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch
import pytest

from src.config.settings import TranslationSettings
from src.io.streaming_docx_loader import (
    StreamingDocxLoader,
    DocumentStream,
    DocumentSegment,
    StreamRegistry
)
from src.io.streaming_errors import (
    MemoryLimitError,
    DocumentCorruptionError,
    SegmentLoadError,
    MemoryMonitoringService
)
from src.io.docx_loader import DocxLoader
from src.io.document_elements import DocumentLoadResult


@pytest.fixture
def mock_docx_file():
    """Create a mock DOCX file for testing."""
    with tempfile.NamedTemporaryFile(suffix='.docx', delete=False) as temp_file:
        # Create a minimal DOCX structure
        with zipfile.ZipFile(temp_file, 'w') as zip_file:
            # Add minimal required files
            zip_file.writestr('[Content_Types].xml', '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
    <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
    <Default Extension="xml" ContentType="application/xml"/>
    <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>''')
            
            zip_file.writestr('_rels/.rels', '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
    <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>''')
            
            zip_file.writestr('word/_rels/document.xml.rels', '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
</Relationships>''')
            
            # Create a document with enough content to test segmentation
            large_content = "This is a test paragraph. " * 1000  # Make it reasonably large
            zip_file.writestr('word/document.xml', f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
    <w:body>
        <w:p><w:t>{large_content}</w:t></w:p>
        <w:p><w:t>Second paragraph for testing.</w:t></w:p>
        <w:p><w:t>Third paragraph with more content.</w:t></w:p>
    </w:body>
</w:document>''')
        
        return Path(temp_file.name)


@pytest.fixture
def streaming_settings():
    """Create settings optimized for streaming tests."""
    return TranslationSettings(
        enable_streaming=True,
        chunk_size_mb=1,  # Small chunks for testing
        max_memory_mb=10,  # Low limit for testing
        prefetch_segments=1,
        auto_cleanup=True,
        stream_threshold_mb=0.001  # Very low threshold for testing
    )


class TestDocumentSegment:
    """Test DocumentSegment functionality."""
    
    def test_segment_creation(self):
        """Test basic segment creation."""
        segment = DocumentSegment("test_segment", 0, 100)
        assert segment.segment_id == "test_segment"
        assert segment.start_element == 0
        assert segment.end_element == 100
        assert not segment.is_loaded
        assert segment.get_memory_usage() == 0
        
    def test_segment_load_unload(self):
        """Test loading and unloading segment data."""
        segment = DocumentSegment("test_segment", 0, 100)
        test_data = b"<xml>test data</xml>"
        
        # Load data
        segment.load_data(test_data)
        assert segment.is_loaded
        assert segment.get_memory_usage() > 0
        assert segment._access_count == 1
        
        # Unload data
        segment.unload_data()
        assert not segment.is_loaded
        assert segment.get_memory_usage() == 0


class TestStreamRegistry:
    """Test StreamRegistry functionality."""
    
    def test_stream_registration(self):
        """Test stream registration and counting."""
        registry = StreamRegistry()
        assert registry.get_stream_count() == 0
        
        mock_stream = Mock()
        mock_stream.get_memory_usage.return_value = 1024
        
        registry.register_stream(mock_stream)
        assert registry.get_stream_count() == 1
        assert registry.get_total_memory_usage() == 1024
        
    def test_cleanup_all_streams(self):
        """Test cleanup of all registered streams."""
        registry = StreamRegistry()
        
        mock_stream1 = Mock()
        mock_stream2 = Mock()
        
        registry.register_stream(mock_stream1)
        registry.register_stream(mock_stream2)
        
        registry.cleanup_all_streams()
        
        mock_stream1.cleanup_oldest_segments.assert_called_once()
        mock_stream2.cleanup_oldest_segments.assert_called_once()


class TestMemoryMonitoringService:
    """Test MemoryMonitoringService functionality."""
    
    def test_memory_monitoring_basic(self):
        """Test basic memory monitoring."""
        monitor = MemoryMonitoringService(max_memory_mb=10)
        
        snapshot = monitor.take_snapshot(
            streaming_memory_mb=5,
            segment_count=3,
            active_streams=1
        )
        
        assert snapshot.streaming_memory_mb == 5
        assert snapshot.segment_count == 3
        assert snapshot.active_streams == 1
        
    def test_memory_limit_check(self):
        """Test memory limit checking."""
        # Use a higher limit that accounts for actual process memory
        monitor = MemoryMonitoringService(max_memory_mb=500)
        
        # Should not raise with normal usage
        snapshot = monitor.take_snapshot(streaming_memory_mb=5)
        monitor.check_memory_limits(snapshot)
        
        # Should raise with excessive usage - use very high streaming memory
        critical_snapshot = monitor.take_snapshot(streaming_memory_mb=1000)
        with pytest.raises(MemoryLimitError):
            monitor.check_memory_limits(critical_snapshot)
            
    def test_memory_stats(self):
        """Test memory statistics reporting."""
        monitor = MemoryMonitoringService(max_memory_mb=10)
        monitor.take_snapshot(streaming_memory_mb=3, segment_count=2, active_streams=1)
        
        stats = monitor.get_memory_stats()
        assert "current_usage_mb" in stats
        assert "limit_mb" in stats
        assert "usage_ratio" in stats
        assert stats["streaming_memory_mb"] == 3


class TestDocumentStream:
    """Test DocumentStream functionality."""
    
    def test_stream_creation(self, mock_docx_file, streaming_settings):
        """Test basic stream creation."""
        monitor = MemoryMonitoringService(streaming_settings.max_memory_mb)
        registry = StreamRegistry()
        
        stream = DocumentStream(
            docx_path=mock_docx_file,
            chunk_size_mb=streaming_settings.chunk_size_mb,
            memory_monitor=monitor,
            stream_registry=registry
        )
        
        assert stream.docx_path == mock_docx_file
        assert stream.chunk_size_bytes == streaming_settings.chunk_size_mb * 1024 * 1024
        assert registry.get_stream_count() == 1
        
    def test_stream_context_manager(self, mock_docx_file, streaming_settings):
        """Test stream as context manager."""
        monitor = MemoryMonitoringService(streaming_settings.max_memory_mb)
        registry = StreamRegistry()
        
        with DocumentStream(
            docx_path=mock_docx_file,
            chunk_size_mb=streaming_settings.chunk_size_mb,
            memory_monitor=monitor,
            stream_registry=registry
        ) as stream:
            assert len(stream._segments) > 0
            
    def test_document_corruption_detection(self, streaming_settings):
        """Test detection of corrupted documents."""
        # Create an invalid DOCX file (not a ZIP)
        with tempfile.NamedTemporaryFile(suffix='.docx', delete=False) as temp_file:
            temp_file.write(b"This is not a valid DOCX file")
            temp_path = Path(temp_file.name)
            
        monitor = MemoryMonitoringService(streaming_settings.max_memory_mb)
        registry = StreamRegistry()
        
        stream = DocumentStream(
            docx_path=temp_path,
            chunk_size_mb=streaming_settings.chunk_size_mb,
            memory_monitor=monitor,
            stream_registry=registry
        )
        
        with pytest.raises(DocumentCorruptionError):
            with stream:
                pass


class TestStreamingDocxLoader:
    """Test StreamingDocxLoader functionality."""
    
    def test_loader_initialization(self, streaming_settings):
        """Test loader initialization."""
        loader = StreamingDocxLoader(streaming_settings)
        assert loader.settings == streaming_settings
        assert loader.memory_monitor is not None
        assert loader.stream_registry is not None
        
    def test_streaming_decision(self, mock_docx_file, streaming_settings):
        """Test decision logic for when to use streaming."""
        loader = StreamingDocxLoader(streaming_settings)
        
        # Should use streaming for the test file (configured with low threshold)
        assert loader.should_use_streaming(mock_docx_file)
        
        # Should not use streaming when disabled
        no_streaming_settings = TranslationSettings(enable_streaming=False)
        no_streaming_loader = StreamingDocxLoader(no_streaming_settings)
        assert not no_streaming_loader.should_use_streaming(mock_docx_file)
        
    def test_stream_creation(self, mock_docx_file, streaming_settings):
        """Test stream creation and management."""
        loader = StreamingDocxLoader(streaming_settings)
        
        with loader.create_stream(mock_docx_file) as stream:
            assert isinstance(stream, DocumentStream)
            assert stream.docx_path == mock_docx_file
            
    def test_monitored_loading(self, mock_docx_file):
        """Test memory-monitored document loading."""
        # Use higher memory limit to avoid triggering limits during test
        settings = TranslationSettings(
            enable_streaming=True,
            max_memory_mb=500,  # Higher limit
            chunk_size_mb=1
        )
        loader = StreamingDocxLoader(settings)
        
        # Test regular loading with monitoring
        document = loader._load_document_monitored(mock_docx_file)
        assert document is not None


class TestBackwardCompatibility:
    """Test backward compatibility of the enhanced DocxLoader."""
    
    def test_legacy_static_methods(self, mock_docx_file):
        """Test that legacy static methods still work."""
        # Test static load_document
        document = DocxLoader.load_document(mock_docx_file)
        assert document is not None
        
        # Test static load_document with elements
        result = DocxLoader.load_document(mock_docx_file, include_elements=True)
        assert isinstance(result, DocumentLoadResult)
        assert result.document is not None
        assert result.elements is not None
        assert result.metadata is not None
        
    def test_instance_methods(self, mock_docx_file, streaming_settings):
        """Test instance-based methods."""
        loader = DocxLoader(streaming_settings)
        
        # Test instance load_document
        document = loader.load_document(mock_docx_file)
        assert document is not None
        
        # Test with elements
        result = loader.load_document(mock_docx_file, include_elements=True)
        assert isinstance(result, DocumentLoadResult)
        
    def test_streaming_integration(self, mock_docx_file):
        """Test integration with streaming for large files."""
        # Create settings that would trigger streaming
        streaming_settings = TranslationSettings(
            enable_streaming=True,
            stream_threshold_mb=0.001,  # Very low threshold
            chunk_size_mb=1
        )
        
        loader = DocxLoader(streaming_settings)
        
        # For large files, should attempt streaming (though may fallback)
        with patch.object(loader.streaming_loader, 'should_use_streaming', return_value=True):
            with patch.object(loader.streaming_loader, 'load_document_streaming') as mock_streaming:
                mock_streaming.return_value = DocumentLoadResult(
                    document=Mock(), elements=[], metadata=Mock()
                )
                
                result = loader.load_document(mock_docx_file, include_elements=True)
                mock_streaming.assert_called_once()
                
    def test_fallback_behavior(self, mock_docx_file):
        """Test fallback from streaming to regular loading."""
        streaming_settings = TranslationSettings(enable_streaming=True, stream_threshold_mb=0.001)
        loader = DocxLoader(streaming_settings)
        
        # Mock streaming to fail, should fallback to regular loading
        with patch.object(loader.streaming_loader, 'should_use_streaming', return_value=True):
            with patch.object(loader.streaming_loader, 'load_document_streaming', side_effect=Exception("Streaming failed")):
                # Should not raise exception, should fallback
                result = loader.load_document(mock_docx_file, include_elements=True)
                assert isinstance(result, DocumentLoadResult)


class TestIntegrationScenarios:
    """Integration tests for real-world scenarios."""
    
    def test_memory_pressure_scenario(self, mock_docx_file):
        """Test behavior under memory pressure."""
        # Configure very low memory limits
        tight_settings = TranslationSettings(
            enable_streaming=True,
            max_memory_mb=1,  # Very low limit
            chunk_size_mb=1,
            stream_threshold_mb=0.001
        )
        
        loader = StreamingDocxLoader(tight_settings)
        
        # Should handle memory pressure gracefully
        with loader.create_stream(mock_docx_file) as stream:
            segments_processed = 0
            for segment in stream:
                segments_processed += 1
                # Simulate processing
                assert segment is not None
                if segments_processed > 2:  # Limit to avoid long test
                    break
                    
    def test_concurrent_streams(self, mock_docx_file, streaming_settings):
        """Test multiple concurrent streams."""
        loader = StreamingDocxLoader(streaming_settings)
        
        streams = []
        try:
            # Create multiple streams
            for _ in range(3):
                stream = DocumentStream(
                    docx_path=mock_docx_file,
                    chunk_size_mb=streaming_settings.chunk_size_mb,
                    memory_monitor=loader.memory_monitor,
                    stream_registry=loader.stream_registry
                )
                stream.__enter__()
                streams.append(stream)
                
            # Check registry tracks all streams
            assert loader.stream_registry.get_stream_count() >= 3
            
        finally:
            # Cleanup all streams
            for stream in streams:
                try:
                    stream.__exit__(None, None, None)
                except:
                    pass


def test_performance_targets(mock_docx_file):
    """Test that performance targets are met."""
    streaming_settings = TranslationSettings(
        enable_streaming=True,
        max_memory_mb=500,
        chunk_size_mb=10
    )
    
    loader = StreamingDocxLoader(streaming_settings)
    
    # Take initial snapshot to populate memory monitor
    loader.memory_monitor.take_snapshot(streaming_memory_mb=0)
    initial_stats = loader.memory_monitor.get_memory_stats()
    
    with loader.create_stream(mock_docx_file) as stream:
        for segment in stream:
            current_stats = loader.memory_monitor.get_memory_stats()
            # Memory should stay within configured limits
            if "current_usage_mb" in current_stats:
                assert current_stats["current_usage_mb"] <= streaming_settings.max_memory_mb
            break  # Just test one segment for performance
            
    # Memory should be cleaned up after stream closes
    final_stats = loader.memory_monitor.get_memory_stats()
    if "current_usage_mb" in initial_stats and "current_usage_mb" in final_stats:
        assert final_stats["current_usage_mb"] <= initial_stats["current_usage_mb"] + 50  # Some tolerance


if __name__ == "__main__":
    pytest.main([__file__])