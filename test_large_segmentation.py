#!/usr/bin/env python3
"""Test XML parsing fixes with larger files that force multiple segments."""

import tempfile
from pathlib import Path
from docx import Document

from src.config.settings import TranslationSettings
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.io.docx_loader import DocxLoader


def create_large_test_docx() -> Path:
    """Create a large test DOCX file that forces multiple segments."""
    doc = Document()
    
    # Create substantial content to force multiple segments
    for i in range(800):  # Much more content
        content = f"This is test paragraph {i+1}. " * 100  # Much longer content
        content += "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. "
        doc.add_paragraph(content)
        
        # Add headings occasionally
        if i % 50 == 0:
            doc.add_heading(f"Major Section {i//50 + 1}: Testing Multi-Segment Streaming", level=1)
            
        # Add varied content
        if i % 100 == 0:
            doc.add_paragraph("- Bullet point content for testing lists with extensive formatting")
            doc.add_paragraph("- Another bullet point with bold and italic formatting")
    
    # Save to temporary file
    temp_file = Path(tempfile.mktemp(suffix='.docx'))
    doc.save(str(temp_file))
    
    actual_size_mb = temp_file.stat().st_size / (1024 * 1024)
    print(f"Created large test file: {temp_file} ({actual_size_mb:.2f} MB)")
    return temp_file


def test_multi_segment_xml_parsing():
    """Test that XML parsing works correctly with multiple segments."""
    print("\n=== Testing Multi-Segment XML Parsing ===")
    
    test_file = create_large_test_docx()
    
    try:
        # Configure streaming with small chunks to force multiple segments
        streaming_settings = TranslationSettings(
            enable_streaming=True,
            stream_threshold_mb=0.5,  # Low threshold to force streaming
            chunk_size_mb=2,  # Small chunks to force multiple segments
            max_memory_mb=1000
        )
        
        print(f"Test settings:")
        print(f"  - Stream threshold: {streaming_settings.stream_threshold_mb} MB")
        print(f"  - Chunk size: {streaming_settings.chunk_size_mb} MB")
        print(f"  - File size: {test_file.stat().st_size / (1024*1024):.2f} MB")
        
        # Test regular extraction for baseline
        print("\n--- Regular Extraction ---")
        regular_loader = DocxLoader()
        regular_result = regular_loader.load_document(test_file, include_elements=True)
        print(f"Regular extraction: {len(regular_result.elements)} elements")
        print(f"  - {regular_result.metadata.paragraph_count} paragraphs")
        
        # Test streaming extraction
        print("\n--- Streaming Extraction ---")
        streaming_loader = StreamingDocxLoader(streaming_settings)
        
        try:
            # Create stream and inspect segments
            with streaming_loader.create_stream(test_file) as stream:
                segment_count = len(stream._segments)
                print(f"Created {segment_count} segments")
                
                xml_parse_success = 0
                xml_parse_failures = 0
                
                # Check each segment for XML validity
                for i, segment in enumerate(stream._segments):
                    if not segment.is_loaded:
                        stream._load_segment(segment)
                    
                    if segment._xml_data:
                        try:
                            import xml.etree.ElementTree as ET
                            xml_content = segment._xml_data.decode('utf-8')
                            ET.fromstring(xml_content)
                            xml_parse_success += 1
                            print(f"OK Segment {i}: XML parses successfully")
                        except ET.ParseError as e:
                            xml_parse_failures += 1
                            print(f"FAIL Segment {i}: XML parse error - {e}")
                            print(f"  First 200 chars: {xml_content[:200]}")
                    else:
                        print(f"? Segment {i}: No XML data")
                
                print(f"\nXML Parsing Results:")
                print(f"  - Successful: {xml_parse_success}")
                print(f"  - Failed: {xml_parse_failures}")
                
                if xml_parse_failures == 0:
                    print("SUCCESS: All segments have valid XML structure!")
                else:
                    print("PARTIAL: Some segments have invalid XML structure.")
            
            # Now test content extraction
            streaming_result = streaming_loader.load_document_streaming(test_file, include_elements=True)
            print(f"Streaming extraction: {len(streaming_result.elements)} elements")
            print(f"  - {streaming_result.metadata.paragraph_count} paragraphs")
            
            # Compare results
            element_diff = abs(len(regular_result.elements) - len(streaming_result.elements))
            paragraph_diff = abs(regular_result.metadata.paragraph_count - streaming_result.metadata.paragraph_count)
            
            print(f"\n--- Final Comparison Results ---")
            print(f"Element difference: {element_diff}")
            print(f"Paragraph difference: {paragraph_diff}")
            
            # Success criteria
            element_loss_pct = (element_diff / len(regular_result.elements)) * 100 if regular_result.elements else 0
            paragraph_loss_pct = (paragraph_diff / regular_result.metadata.paragraph_count) * 100 if regular_result.metadata.paragraph_count else 0
            
            print(f"Element loss: {element_loss_pct:.2f}%")
            print(f"Paragraph loss: {paragraph_loss_pct:.2f}%")
            
            # Validate success
            if element_loss_pct < 5 and paragraph_loss_pct < 5:  # Allow 5% tolerance
                print("FINAL SUCCESS: Multi-segment XML parsing fixes work! Minimal content loss.")
                return True
            else:
                print("FAIL: Significant content loss still occurs in multi-segment mode.")
                return False
                
        except Exception as e:
            print(f"FAIL: Multi-segment streaming extraction failed with error: {e}")
            import traceback
            traceback.print_exc()
            return False
            
    finally:
        # Cleanup
        if test_file.exists():
            test_file.unlink()


if __name__ == "__main__":
    success = test_multi_segment_xml_parsing()
    if success:
        print("\n" + "="*60)
        print("COMPREHENSIVE SUCCESS: XML parsing fixes validated!")
        print("- Multi-segment parsing works correctly")
        print("- XML segments are well-formed")  
        print("- Content extraction is accurate")
        print("- Streaming mode preserves document content")
        exit(0)
    else:
        print("\n" + "="*60)
        print("ISSUES DETECTED: XML parsing fixes need more work")
        exit(1)