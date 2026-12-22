"""Memory streaming solution for large DOCX documents to prevent OOM crashes."""

from __future__ import annotations

import gc
import io
import os
import re
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union
from weakref import WeakSet
import threading
import time
from contextlib import contextmanager

from docx import Document
from docx.document import Document as DocxDocument

from src.config.settings import TranslationSettings
from src.io.document_elements import DocumentElement, DocumentLoadResult, DocumentMetadata
from src.io.streaming_errors import (
    error_handling_context,
    MemoryMonitoringService,
    MemoryLimitError,
    SegmentLoadError,
    DocumentCorruptionError,
    RecoveryStrategy,
    StreamingError
)
from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class StreamRegistry:
    """Registry for managing active document streams."""
    
    def __init__(self):
        self._active_streams: WeakSet[DocumentStream] = WeakSet()
        self._lock = threading.RLock()
        
    def register_stream(self, stream: 'DocumentStream') -> None:
        """Register a stream for monitoring."""
        with self._lock:
            self._active_streams.add(stream)
            
    def get_total_memory_usage(self) -> int:
        """Get total memory usage across all streams."""
        with self._lock:
            total_memory = 0
            for stream in self._active_streams:
                total_memory += stream.get_memory_usage()
            return total_memory
            
    def get_stream_count(self) -> int:
        """Get count of active streams."""
        with self._lock:
            return len(self._active_streams)
            
    def cleanup_all_streams(self) -> None:
        """Trigger cleanup on all active streams."""
        with self._lock:
            for stream in list(self._active_streams):
                try:
                    stream.cleanup_oldest_segments()
                except Exception as e:
                    LOGGER.warning(f"Failed to cleanup stream: {e}")


class DocumentSegment:
    """Represents a segment of a DOCX document that can be loaded/unloaded."""
    
    def __init__(
        self,
        segment_id: str,
        start_element: int,
        end_element: int,
        xml_data: Optional[bytes] = None
    ):
        self.segment_id = segment_id
        self.start_element = start_element
        self.end_element = end_element
        self._xml_data = xml_data
        self._elements: Optional[List[DocumentElement]] = None
        self._loaded_at = time.time() if xml_data else None
        self._access_count = 0
        
    @property
    def is_loaded(self) -> bool:
        """Check if segment data is currently loaded in memory."""
        return self._xml_data is not None
        
    @property
    def last_accessed(self) -> float:
        """Get timestamp of last access."""
        return self._loaded_at or 0
        
    def get_memory_usage(self) -> int:
        """Get estimated memory usage in bytes."""
        usage = 0
        if self._xml_data:
            usage += len(self._xml_data)
        if self._elements:
            # Rough estimate: 1KB per element
            usage += len(self._elements) * 1024
        return usage
        
    def load_data(self, xml_data: bytes) -> None:
        """Load XML data into memory."""
        self._xml_data = xml_data
        self._loaded_at = time.time()
        self._access_count += 1
        
    def unload_data(self) -> None:
        """Unload data from memory to free space."""
        if self._xml_data:
            LOGGER.debug(f"Unloading segment {self.segment_id}")
            self._xml_data = None
            self._elements = None
            
    def get_elements(self, builder_func) -> List[DocumentElement]:
        """Get elements, building them if not cached."""
        if self._elements is None and self._xml_data:
            self._elements = builder_func(self._xml_data)
            self._access_count += 1
        return self._elements or []


class DocumentStream:
    """Iterator over document segments with memory-aware loading."""
    
    def __init__(
        self,
        docx_path: Path,
        chunk_size_mb: int = 10,
        prefetch_segments: int = 2,
        auto_cleanup: bool = True,
        memory_monitor: Optional[MemoryMonitoringService] = None,
        stream_registry: Optional[StreamRegistry] = None
    ):
        self.docx_path = docx_path
        self.chunk_size_bytes = chunk_size_mb * 1024 * 1024
        self.prefetch_segments = prefetch_segments
        self.auto_cleanup = auto_cleanup
        self.memory_monitor = memory_monitor
        self.stream_registry = stream_registry
        
        self._segments: List[DocumentSegment] = []
        self._current_index = 0
        self._zip_file: Optional[zipfile.ZipFile] = None
        self._temp_file: Optional[tempfile.NamedTemporaryFile] = None
        self._lock = threading.RLock()
        self._retry_count = 0
        self._max_retries = 3
        
        if stream_registry:
            stream_registry.register_stream(self)
            
    def __enter__(self) -> 'DocumentStream':
        """Context manager entry."""
        self._open_document()
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit with cleanup."""
        self.close()
        
    def _open_document(self) -> None:
        """Open the DOCX file and analyze structure."""
        try:
            self._zip_file = zipfile.ZipFile(self.docx_path, 'r')
            self._analyze_document_structure()
        except zipfile.BadZipFile as e:
            LOGGER.error(f"Failed to open DOCX file: {e}")
            self.close()
            raise DocumentCorruptionError(
                f"Invalid DOCX file format: {str(e)}",
                file_path=self.docx_path,
                original_error=e
            )
        except Exception as e:
            LOGGER.error(f"Failed to open DOCX file: {e}")
            self.close()
            raise
            
    def _analyze_document_structure(self) -> None:
        """Analyze document structure to create XML-aware segments."""
        if not self._zip_file:
            return
            
        try:
            # Read the main document.xml to understand structure
            document_xml = self._zip_file.read('word/document.xml')
            xml_str = document_xml.decode('utf-8')
            
            # Extract XML declaration and namespace information
            xml_declaration = ""
            doc_start_pos = 0
            
            if xml_str.startswith('<?xml'):
                declaration_end = xml_str.find('?>') + 2
                xml_declaration = xml_str[:declaration_end]
                doc_start_pos = declaration_end
                
            # Find document root element with namespaces
            root_start = xml_str.find('<w:document', doc_start_pos)
            if root_start == -1:
                raise ValueError("Could not find document root element")
                
            # Extract namespace declarations from document root
            root_end = xml_str.find('>', root_start)
            document_tag_with_ns = xml_str[root_start:root_end + 1]
            
            # Find all paragraph boundaries for XML-aware segmentation
            paragraph_boundaries = self._find_paragraph_boundaries(xml_str)
            
            if len(paragraph_boundaries) <= 1:
                # Single segment if no paragraphs found or very small document
                segment = DocumentSegment(
                    segment_id="segment_0",
                    start_element=0,
                    end_element=len(document_xml),
                    xml_data=document_xml
                )
                self._segments.append(segment)
                LOGGER.info(f"Created 1 segment for small document")
                return
            
            # Create segments based on paragraph boundaries and size constraints
            segments = self._create_xml_aware_segments(
                xml_str, paragraph_boundaries, xml_declaration, document_tag_with_ns
            )
            
            for i, (start_pos, end_pos, segment_xml) in enumerate(segments):
                segment = DocumentSegment(
                    segment_id=f"segment_{i}",
                    start_element=start_pos,
                    end_element=end_pos,
                    xml_data=segment_xml.encode('utf-8')
                )
                self._segments.append(segment)
                
            LOGGER.info(f"Created {len(self._segments)} XML-aware segments for document")
            
        except Exception as e:
            LOGGER.error(f"Failed to analyze document structure: {e}")
            raise
            
    def _find_paragraph_boundaries(self, xml_str: str) -> List[int]:
        """Find paragraph start and end positions for segmentation."""
        import re
        
        boundaries = [0]  # Start of document body content
        
        # Find paragraph start positions
        para_pattern = r'<w:p(?:\s[^>]*)?>'
        for match in re.finditer(para_pattern, xml_str):
            boundaries.append(match.start())
            
        # Find paragraph end positions
        para_end_pattern = r'</w:p>'
        for match in re.finditer(para_end_pattern, xml_str):
            boundaries.append(match.end())
            
        # Add document end
        boundaries.append(len(xml_str))
        
        # Sort and remove duplicates
        boundaries = sorted(set(boundaries))
        return boundaries
        
    def _create_xml_aware_segments(
        self,
        xml_str: str,
        boundaries: List[int],
        xml_declaration: str,
        document_tag_with_ns: str
    ) -> List[Tuple[int, int, str]]:
        """Create XML-aware segments that respect complete paragraph boundaries."""
        import re
        
        segments = []
        
        # Find complete paragraph elements (including their full XML tags)
        paragraph_pattern = r'<w:p(?:\s[^>]*)?>(.*?)</w:p>'
        paragraph_matches = list(re.finditer(paragraph_pattern, xml_str, re.DOTALL))
        
        if not paragraph_matches:
            # No paragraphs found, return entire document as single segment
            wrapped_xml = self._create_complete_document(xml_str, xml_declaration, document_tag_with_ns)
            return [(0, len(xml_str), wrapped_xml)]
            
        LOGGER.debug(f"Found {len(paragraph_matches)} complete paragraphs for segmentation")
        
        # Group complete paragraphs into segments based on target size
        target_size = self.chunk_size_bytes
        current_segment_paragraphs = []
        current_segment_size = 0
        
        # Extract document structure elements (before first paragraph)
        first_para_start = paragraph_matches[0].start()
        document_header = xml_str[:first_para_start]
        
        # Extract document closing elements (after last paragraph)
        last_para_end = paragraph_matches[-1].end()
        document_footer = xml_str[last_para_end:]
        
        for i, match in enumerate(paragraph_matches):
            paragraph_xml = match.group(0)  # Complete paragraph with tags
            paragraph_size = len(paragraph_xml.encode('utf-8'))
            
            # Check if adding this paragraph would exceed target size
            if (current_segment_size + paragraph_size > target_size and
                current_segment_paragraphs):  # Don't create empty segments
                
                # Create segment from current paragraphs
                segment_content = ''.join(current_segment_paragraphs)
                segment_xml = self._create_complete_document(
                    segment_content, xml_declaration, document_tag_with_ns
                )
                
                # Calculate original positions for this segment
                start_pos = len(document_header) if not segments else segments[-1][1]
                end_pos = start_pos + len(segment_content)
                
                segments.append((start_pos, end_pos, segment_xml))
                
                # Reset for next segment
                current_segment_paragraphs = []
                current_segment_size = 0
            
            # Add paragraph to current segment
            current_segment_paragraphs.append(paragraph_xml)
            current_segment_size += paragraph_size
            
        # Add final segment if there are remaining paragraphs
        if current_segment_paragraphs:
            segment_content = ''.join(current_segment_paragraphs)
            segment_xml = self._create_complete_document(
                segment_content, xml_declaration, document_tag_with_ns
            )
            
            start_pos = len(document_header) if not segments else segments[-1][1]
            end_pos = start_pos + len(segment_content)
            segments.append((start_pos, end_pos, segment_xml))
            
        LOGGER.info(f"Created {len(segments)} XML-compliant segments with complete paragraphs")
        return segments
        
    def _create_complete_document(self, content: str, xml_declaration: str, document_tag_with_ns: str) -> str:
        """Create a complete, valid XML document from paragraph content."""
        # Clean content and ensure it's ready for wrapping
        content = content.strip()
        
        # Extract namespace declarations from document tag
        ns_start = document_tag_with_ns.find(' ')
        if ns_start > 0:
            ns_declarations = document_tag_with_ns[ns_start:document_tag_with_ns.rfind('>')]
        else:
            # Default namespace declarations for Word documents
            ns_declarations = (' xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                             'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                             'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"')
        
        # Build complete XML document structure
        if xml_declaration:
            # Use original XML declaration
            xml_doc = f'{xml_declaration}\n<w:document{ns_declarations}><w:body>{content}</w:body></w:document>'
        else:
            # Create minimal XML declaration
            xml_doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document{ns_declarations}><w:body>{content}</w:body></w:document>'
            
        return xml_doc

    def _wrap_segment_xml(self, content: str, document_tag_with_ns: str) -> str:
        """Legacy wrapper - redirects to _create_complete_document for consistency."""
        return self._create_complete_document(content, "", document_tag_with_ns)
            
    def __iter__(self) -> Iterator[DocumentSegment]:
        """Iterator interface."""
        self._current_index = 0
        return self
        
    def __next__(self) -> DocumentSegment:
        """Get next segment."""
        if self._current_index >= len(self._segments):
            raise StopIteration
            
        segment = self._segments[self._current_index]
        
        # Load current segment if not loaded
        if not segment.is_loaded:
            self._load_segment(segment)
            
        # Prefetch next segments
        self._prefetch_segments()
        
        # Cleanup if auto-cleanup enabled
        if self.auto_cleanup and self.memory_monitor:
            try:
                # Take snapshot and check memory limits
                streaming_memory = self.stream_registry.get_total_memory_usage() if self.stream_registry else self.get_memory_usage()
                snapshot = self.memory_monitor.take_snapshot(
                    streaming_memory_mb=streaming_memory / (1024 * 1024),
                    segment_count=len(self._segments),
                    active_streams=self.stream_registry.get_stream_count() if self.stream_registry else 1
                )
                self.memory_monitor.check_memory_limits(snapshot)
            except MemoryLimitError as e:
                LOGGER.warning(f"Memory limit exceeded: {e}")
                if RecoveryStrategy.handle_memory_limit_error(e, self.memory_monitor):
                    LOGGER.info("Memory cleanup successful")
                else:
                    LOGGER.error("Failed to recover from memory limit error")
                    raise
            
        self._current_index += 1
        return segment
        
    def _load_segment(self, segment: DocumentSegment) -> None:
        """Load a specific segment into memory."""
        if not self._zip_file:
            raise RuntimeError("Document not opened")
            
        try:
            with self._lock:
                # For XML-aware segments, data might already be loaded during analysis
                if segment.is_loaded:
                    LOGGER.debug(f"Segment {segment.segment_id} already loaded")
                    return
                
                # If not loaded, read from the zip file
                # This should not normally happen with XML-aware segmentation
                # but kept as fallback for compatibility
                document_xml = self._zip_file.read('word/document.xml')
                segment_data = document_xml[segment.start_element:segment.end_element]
                segment.load_data(segment_data)
                
                LOGGER.debug(f"Loaded segment {segment.segment_id}, size: {len(segment_data)} bytes")
                
        except Exception as e:
            LOGGER.error(f"Failed to load segment {segment.segment_id}: {e}")
            raise
            
    def _prefetch_segments(self) -> None:
        """Prefetch upcoming segments for better performance."""
        end_index = min(
            self._current_index + self.prefetch_segments + 1,
            len(self._segments)
        )
        
        for i in range(self._current_index + 1, end_index):
            segment = self._segments[i]
            if not segment.is_loaded:
                self._load_segment(segment)
                
    def cleanup_oldest_segments(self) -> None:
        """Cleanup oldest segments to free memory."""
        with self._lock:
            # Sort segments by last access time
            loaded_segments = [s for s in self._segments if s.is_loaded]
            loaded_segments.sort(key=lambda x: x.last_accessed)
            
            # Unload oldest segments (keep recent ones)
            keep_count = max(1, self.prefetch_segments)
            for segment in loaded_segments[:-keep_count]:
                segment.unload_data()
                
    def get_memory_usage(self) -> int:
        """Get current memory usage of this stream."""
        with self._lock:
            return sum(segment.get_memory_usage() for segment in self._segments)
            
    def close(self) -> None:
        """Close the stream and cleanup resources."""
        with self._lock:
            if self._zip_file:
                self._zip_file.close()
                self._zip_file = None
                
            if self._temp_file:
                self._temp_file.close()
                self._temp_file = None
                
            # Cleanup all segments
            for segment in self._segments:
                segment.unload_data()
                
        LOGGER.debug("DocumentStream closed")


class StreamingDocxLoader:
    """Memory-efficient DOCX loader for large documents."""
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
        self.memory_monitor = MemoryMonitoringService(self.settings.max_memory_mb)
        self.stream_registry = StreamRegistry()
        
    @contextmanager
    def create_stream(self, path: Path) -> Iterator[DocumentStream]:
        """Create a document stream with proper resource management."""
        stream = DocumentStream(
            docx_path=path,
            chunk_size_mb=self.settings.chunk_size_mb,
            prefetch_segments=self.settings.prefetch_segments,
            auto_cleanup=self.settings.auto_cleanup,
            memory_monitor=self.memory_monitor,
            stream_registry=self.stream_registry
        )
        
        try:
            with stream:
                yield stream
        finally:
            stream.close()
            
    def should_use_streaming(self, path: Path) -> bool:
        """Determine if streaming should be used for this file."""
        if not self.settings.enable_streaming:
            return False
            
        try:
            file_size_mb = path.stat().st_size / (1024 * 1024)
            return file_size_mb >= self.settings.stream_threshold_mb
        except Exception:
            return False
            
    def load_document_streaming(
        self, 
        path: Path, 
        *, 
        include_elements: bool = False
    ) -> Union[DocxDocument, DocumentLoadResult]:
        """Load document using streaming approach."""
        if not include_elements:
            # For simple document loading, fall back to regular approach
            # but with memory monitoring
            return self._load_document_monitored(path)
            
        elements: List[DocumentElement] = []
        metadata_parts: List[DocumentMetadata] = []
        
        with self.create_stream(path) as stream:
            for segment in stream:
                # Process this segment
                segment_elements, segment_metadata = self._process_segment(segment)
                elements.extend(segment_elements)
                metadata_parts.append(segment_metadata)
                
        # Combine metadata from all segments
        combined_metadata = self._combine_metadata(metadata_parts, path)
        
        # Create a lightweight document reference
        # Note: In production, we might want to create a proxy document
        document = Document()  # Placeholder
        
        return DocumentLoadResult(
            document=document,
            elements=elements,
            metadata=combined_metadata
        )
        
    def _load_document_monitored(self, path: Path) -> DocxDocument:
        """Load document with memory monitoring but no streaming."""
        with error_handling_context(
            "load_document_monitored",
            file_path=path,
            memory_monitor=self.memory_monitor
        ):
            document = Document(str(path))
            return document
        
    def _process_segment(self, segment: DocumentSegment) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Process a document segment to extract elements."""
        from src.io.document_elements import (
            DocumentElement, DocumentMetadata, ParagraphElement,
            ElementKind, InlineSpan
        )
        
        elements: List[DocumentElement] = []
        metadata = DocumentMetadata()
        
        try:
            # Get the XML data from the segment
            xml_data = segment._xml_data
            if not xml_data:
                LOGGER.warning(f"No XML data in segment {segment.segment_id}")
                return elements, metadata
            
            # Parse XML - segments now come pre-wrapped with proper XML structure
            xml_content = xml_data.decode('utf-8', errors='replace')
            
            try:
                root = ET.fromstring(xml_content)
            except ET.ParseError as e:
                LOGGER.warning(f"XML parse error in segment {segment.segment_id}: {e}")
                LOGGER.debug(f"Failed XML content (first 500 chars): {xml_content[:500]}")
                # Try to extract text content without XML parsing
                fallback_elements, fallback_metadata = self._extract_text_fallback(segment, xml_content)
                if fallback_elements:
                    LOGGER.info(f"Recovered {len(fallback_elements)} elements via fallback extraction")
                    return fallback_elements, fallback_metadata
                else:
                    LOGGER.error(f"Complete extraction failure for segment {segment.segment_id}")
                    # Return empty results but don't fail completely
                    return elements, metadata
                
            # Define Word XML namespace
            ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            
            # Extract paragraphs
            paragraph_count = 0
            for para_elem in root.findall('.//w:p', ns):
                paragraph_count += 1
                
                # Extract text from paragraph
                text_content = ""
                spans = []
                
                for run in para_elem.findall('.//w:r', ns):
                    run_text = ""
                    for text_elem in run.findall('.//w:t', ns):
                        if text_elem.text:
                            run_text += text_elem.text
                    
                    if run_text:
                        text_content += run_text
                        
                        # Check for formatting
                        run_props = run.find('w:rPr', ns)
                        bold = run_props is not None and run_props.find('w:b', ns) is not None
                        italic = run_props is not None and run_props.find('w:i', ns) is not None
                        underline = run_props is not None and run_props.find('w:u', ns) is not None
                        
                        span = InlineSpan(
                            text=run_text,
                            bold=bold,
                            italic=italic,
                            underline=underline
                        )
                        spans.append(span)
                
                if text_content.strip():  # Only add non-empty paragraphs
                    # Check if it's a heading
                    is_heading = False
                    heading_level = None
                    style_name = None
                    
                    para_props = para_elem.find('w:pPr', ns)
                    if para_props is not None:
                        style_ref = para_props.find('w:pStyle', ns)
                        if style_ref is not None:
                            style_name = style_ref.get(f'{{{ns["w"]}}}val', '')
                            if 'heading' in style_name.lower() or 'title' in style_name.lower():
                                is_heading = True
                                # Extract heading level from style name
                                level_match = re.search(r'heading\s*(\d+)', style_name.lower())
                                if level_match:
                                    heading_level = int(level_match.group(1))
                    
                    element = ParagraphElement(
                        kind=ElementKind.PARAGRAPH,
                        location=(f"segment_{segment.segment_id}", f"paragraph_{paragraph_count}"),
                        text=text_content.strip(),
                        style_name=style_name,
                        spans=spans,
                        is_heading=is_heading,
                        heading_level=heading_level,
                        paragraph_index=paragraph_count
                    )
                    elements.append(element)
            
            # Update metadata
            metadata.paragraph_count = paragraph_count
            metadata.statistics["processed_segment"] = segment.segment_id
            
            LOGGER.debug(f"Processed segment {segment.segment_id}: {paragraph_count} paragraphs, {len(elements)} elements")
            
        except Exception as e:
            LOGGER.error(f"Error processing segment {segment.segment_id}: {e}")
            # Return partial results even on error
            
        return elements, metadata
        
    def _extract_text_fallback(self, segment: DocumentSegment, xml_content: str) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Fallback text extraction when XML parsing fails."""
        from src.io.document_elements import (
            DocumentElement, DocumentMetadata, ParagraphElement, ElementKind
        )
        
        elements: List[DocumentElement] = []
        metadata = DocumentMetadata()
        
        try:
            # Simple regex-based text extraction
            # Look for text between <w:t> tags
            text_pattern = r'<w:t[^>]*>(.*?)</w:t>'
            matches = re.findall(text_pattern, xml_content, re.DOTALL)
            
            if matches:
                combined_text = ' '.join(matches).strip()
                if combined_text:
                    element = ParagraphElement(
                        kind=ElementKind.PARAGRAPH,
                        location=(f"segment_{segment.segment_id}", "fallback_paragraph"),
                        text=combined_text,
                        paragraph_index=1
                    )
                    elements.append(element)
                    metadata.paragraph_count = 1
                    
            LOGGER.debug(f"Fallback extraction for segment {segment.segment_id}: {len(elements)} elements")
            
        except Exception as e:
            LOGGER.error(f"Fallback extraction failed for segment {segment.segment_id}: {e}")
            
        return elements, metadata
        
    def _combine_metadata(
        self, 
        metadata_parts: List[DocumentMetadata], 
        source_path: Path
    ) -> DocumentMetadata:
        """Combine metadata from multiple segments."""
        combined = DocumentMetadata()
        
        # Aggregate counts
        for metadata in metadata_parts:
            combined.paragraph_count += metadata.paragraph_count
            combined.table_count += metadata.table_count
            combined.image_count += metadata.image_count
            combined.section_count = max(combined.section_count, metadata.section_count)
            combined.has_headers = combined.has_headers or metadata.has_headers
            combined.has_footers = combined.has_footers or metadata.has_footers
            
        # Set source path
        combined.statistics["source_path"] = str(source_path)
        
        return combined


__all__ = [
    "StreamingDocxLoader",
    "DocumentStream",
    "DocumentSegment",
    "StreamRegistry"
]