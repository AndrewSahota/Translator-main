#!/usr/bin/env python3
"""Debug script to reproduce and analyze XML parsing errors in streaming mode."""

import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from docx import Document

from src.config.settings import TranslationSettings
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.io.docx_loader import DocxLoader


def create_test_docx_with_many_paragraphs() -> Path:
    """Create a test DOCX with many paragraphs to force segmentation."""
    doc = Document()
    
    # Create enough content to force multiple segments
    for i in range(100):
        content = f"This is paragraph {i+1}. " * 50  # Make each paragraph substantial
        doc.add_paragraph(content)
        
        if i % 20 == 0:
            doc.add_heading(f"Section {i//20 + 1}", level=1)
    
    # Save to temporary file
    temp_file = Path(tempfile.mktemp(suffix='.docx'))
    doc.save(str(temp_file))
    
    actual_size_mb = temp_file.stat().st_size / (1024 * 1024)
    print(f"Created test file: {temp_file} ({actual_size_mb:.2f} MB)")
    return temp_file


def analyze_raw_xml_structure(docx_path: Path):
    """Analyze the raw XML structure to understand segmentation issues."""
    print("\n=== Analyzing Raw XML Structure ===")
    
    with zipfile.ZipFile(docx_path, 'r') as zip_file:
        document_xml = zip_file.read('word/document.xml')
        print(f"Total XML size: {len(document_xml)} bytes")
        
        # Show first and last parts of XML
        xml_str = document_xml.decode('utf-8')
        print(f"\nFirst 500 chars:")
        print(xml_str[:500])
        
        print(f"\nLast 500 chars:")
        print(xml_str[-500:])
        
        # Find paragraph boundaries
        import re
        paragraph_starts = [m.start() for m in re.finditer(r'<w:p[>\s]', xml_str)]
        paragraph_ends = [m.end() for m in re.finditer(r'</w:p>', xml_str)]
        
        print(f"\nFound {len(paragraph_starts)} paragraph starts and {len(paragraph_ends)} paragraph ends")
        print(f"First 10 paragraph start positions: {paragraph_starts[:10]}")
        print(f"Last 10 paragraph end positions: {paragraph_ends[-10:]}")
        
        return document_xml, paragraph_starts, paragraph_ends


def simulate_current_segmentation(document_xml: bytes, chunk_size_mb: float = 0.05):
    """Simulate the current byte-based segmentation and show the problems."""
    print(f"\n=== Simulating Current Segmentation (chunk_size={chunk_size_mb}MB) ===")
    
    chunk_size_bytes = int(chunk_size_mb * 1024 * 1024)
    total_size = len(document_xml)
    segments_needed = max(1, (total_size + chunk_size_bytes - 1) // chunk_size_bytes)
    segment_size = total_size // segments_needed
    
    print(f"Total size: {total_size} bytes")
    print(f"Segments needed: {segments_needed}")
    print(f"Segment size: {segment_size} bytes")
    
    xml_str = document_xml.decode('utf-8', errors='replace')
    
    for i in range(min(3, segments_needed)):  # Only show first 3 segments
        start_pos = i * segment_size
        end_pos = min((i + 1) * segment_size, total_size)
        segment_data = xml_str[start_pos:end_pos]
        
        print(f"\n--- Segment {i} ({start_pos}-{end_pos}) ---")
        print(f"Starts with: {segment_data[:100]!r}")
        print(f"Ends with: {segment_data[-100:]!r}")
        
        # Try to parse this segment
        try:
            # Try with basic wrapping
            wrapped_xml = f'<root xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">{segment_data}</root>'
            ET.fromstring(wrapped_xml)
            print("OK Segment parses successfully with basic wrapping")
        except ET.ParseError as e:
            print(f"X XML Parse Error: {e}")
            
            # Show the problematic area
            error_line = str(e).split('line')[1].split(',')[0].strip() if 'line' in str(e) else "unknown"
            print(f"  Error around line {error_line}")


def test_regular_vs_streaming_extraction(docx_path: Path):
    """Test regular vs streaming extraction to show the difference."""
    print("\n=== Comparing Regular vs Streaming Extraction ===")
    
    # Regular extraction
    regular_loader = DocxLoader()
    regular_result = regular_loader.load_document(docx_path, include_elements=True)
    print(f"Regular extraction: {len(regular_result.elements)} elements")
    print(f"  - {regular_result.metadata.paragraph_count} paragraphs")
    
    # Streaming extraction
    streaming_settings = TranslationSettings(
        enable_streaming=True,
        stream_threshold_mb=0.1,  # Low threshold to force streaming
        chunk_size_mb=1  # Small chunks to force multiple segments
    )
    
    streaming_loader = StreamingDocxLoader(streaming_settings)
    
    try:
        streaming_result = streaming_loader.load_document_streaming(docx_path, include_elements=True)
        print(f"Streaming extraction: {len(streaming_result.elements)} elements")
        print(f"  - {streaming_result.metadata.paragraph_count} paragraphs")
        
        # Compare the difference
        element_diff = len(regular_result.elements) - len(streaming_result.elements)
        paragraph_diff = regular_result.metadata.paragraph_count - streaming_result.metadata.paragraph_count
        
        print(f"\nDifference:")
        print(f"  - Elements lost: {element_diff}")
        print(f"  - Paragraphs lost: {paragraph_diff}")
        
        if element_diff > 0:
            print(f"  ⚠️  Streaming mode lost {element_diff} elements!")
            
    except Exception as e:
        print(f"Streaming extraction failed: {e}")
        import traceback
        traceback.print_exc()


def main():
    """Run the diagnostic analysis."""
    print("XML Segmentation Debugging Tool")
    print("=" * 50)
    
    # Create test file
    test_file = create_test_docx_with_many_paragraphs()
    
    try:
        # Analyze the raw XML structure
        document_xml, para_starts, para_ends = analyze_raw_xml_structure(test_file)
        
        # Simulate current segmentation to show problems
        simulate_current_segmentation(document_xml)
        
        # Compare regular vs streaming extraction
        test_regular_vs_streaming_extraction(test_file)
        
    finally:
        # Cleanup
        if test_file.exists():
            test_file.unlink()


if __name__ == "__main__":
    main()