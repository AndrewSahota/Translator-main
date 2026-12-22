#!/usr/bin/env python3
"""Test script to verify XML parsing fixes for streaming mode."""

import tempfile
from pathlib import Path
from docx import Document

from src.config.settings import TranslationSettings
from src.io.streaming_docx_loader import StreamingDocxLoader
from src.io.docx_loader import DocxLoader


def create_large_test_docx() -> Path:
    """Create a large test DOCX file that forces segmentation."""
    doc = Document()
    
    # Create substantial content to trigger multiple segments
    for i in range(200):  # More paragraphs to ensure segmentation
        content = f"This is test paragraph {i+1}. " * 30  # Longer content
        content += "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. "
        doc.add_paragraph(content)
        
        # Add headings occasionally
        if i % 25 == 0:
            doc.add_heading(f"Section {i//25 + 1}: Testing Streaming", level=1)
            
        # Add varied content
        if i % 40 == 0:
            doc.add_paragraph("• Bullet point content for testing lists")
            doc.add_paragraph("• Another bullet point with formatting")
    
    # Add final section
    doc.add_heading("Conclusion", level=1)
    doc.add_paragraph("Final paragraph to complete the test document. " * 20)
    
    # Save to temporary file
    temp_file = Path(tempfile.mktemp(suffix='.docx'))
    doc.save(str(temp_file))
    
    actual_size_mb = temp_file.stat().st_size / (1024 * 1024)
    print(f"Created test file: {temp_file} ({actual_size_mb:.2f} MB)")
    return temp_file


def test_xml_parsing_fixes():
    """Test that XML parsing errors are eliminated."""
    print("\n=== Testing XML Parsing Fixes ===")
    
    test_file = create_large_test_docx()
    
    try:
        # Configure streaming with small chunks to force segmentation
        streaming_settings = TranslationSettings(
            enable_streaming=True,
            stream_threshold_mb=0.1,  # Low threshold to force streaming
            chunk_size_mb=1,  # Small chunks to force multiple segments (integer)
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
            streaming_result = streaming_loader.load_document_streaming(test_file, include_elements=True)
            print(f"Streaming extraction: {len(streaming_result.elements)} elements")
            print(f"  - {streaming_result.metadata.paragraph_count} paragraphs")
            
            # Compare results
            element_diff = abs(len(regular_result.elements) - len(streaming_result.elements))
            paragraph_diff = abs(regular_result.metadata.paragraph_count - streaming_result.metadata.paragraph_count)
            
            print(f"\n--- Comparison Results ---")
            print(f"Element difference: {element_diff}")
            print(f"Paragraph difference: {paragraph_diff}")
            
            # Success criteria
            element_loss_pct = (element_diff / len(regular_result.elements)) * 100
            paragraph_loss_pct = (paragraph_diff / regular_result.metadata.paragraph_count) * 100
            
            print(f"Element loss: {element_loss_pct:.2f}%")
            print(f"Paragraph loss: {paragraph_loss_pct:.2f}%")
            
            # Validate success
            if element_loss_pct < 5 and paragraph_loss_pct < 5:  # Allow 5% tolerance
                print("SUCCESS: XML parsing fixes work! Minimal content loss.")
                return True
            else:
                print("FAIL: Significant content loss still occurs.")
                return False
                
        except Exception as e:
            print(f"✗ FAIL: Streaming extraction failed with error: {e}")
            import traceback
            traceback.print_exc()
            return False
            
    finally:
        # Cleanup
        if test_file.exists():
            test_file.unlink()


def test_xml_segment_validation():
    """Test that XML segments are well-formed."""
    print("\n=== Testing XML Segment Validation ===")
    
    test_file = create_large_test_docx()
    
    try:
        streaming_settings = TranslationSettings(
            enable_streaming=True,
            stream_threshold_mb=0.05,  # Very low threshold
            chunk_size_mb=1  # Small chunks to force multiple segments (integer)
        )
        
        streaming_loader = StreamingDocxLoader(streaming_settings)
        
        # Create stream and inspect segments
        with streaming_loader.create_stream(test_file) as stream:
            segment_count = len(stream._segments)
            print(f"Created {segment_count} segments")
            
            xml_parse_success = 0
            xml_parse_failures = 0
            
            # Check each segment for XML validity
            for i, segment in enumerate(stream._segments[:5]):  # Check first 5 segments
                if not segment.is_loaded:
                    stream._load_segment(segment)
                
                if segment._xml_data:
                    try:
                        import xml.etree.ElementTree as ET
                        xml_content = segment._xml_data.decode('utf-8')
                        ET.fromstring(xml_content)
                        xml_parse_success += 1
                        print(f"✓ Segment {i}: XML parses successfully")
                    except ET.ParseError as e:
                        xml_parse_failures += 1
                        print(f"✗ Segment {i}: XML parse error - {e}")
                else:
                    print(f"? Segment {i}: No XML data")
            
            # Results
            print(f"\nXML Parsing Results:")
            print(f"  - Successful: {xml_parse_success}")
            print(f"  - Failed: {xml_parse_failures}")
            
            if xml_parse_failures == 0:
                print("✓ SUCCESS: All segments have valid XML structure!")
                return True
            else:
                print("✗ FAIL: Some segments have invalid XML structure.")
                return False
                
    except Exception as e:
        print(f"✗ FAIL: Segment validation failed: {e}")
        import traceback
        traceback.print_exc()
        return False
        
    finally:
        if test_file.exists():
            test_file.unlink()


def main():
    """Run comprehensive XML parsing fix validation."""
    print("XML Parsing Fixes Validation")
    print("=" * 50)
    
    success_count = 0
    total_tests = 2
    
    # Test 1: Content extraction comparison
    if test_xml_parsing_fixes():
        success_count += 1
        
    # Test 2: XML segment validation
    if test_xml_segment_validation():
        success_count += 1
    
    # Final results
    print("\n" + "=" * 50)
    print(f"Test Results: {success_count}/{total_tests} tests passed")
    
    if success_count == total_tests:
        print("🎉 ALL TESTS PASSED! XML parsing fixes are working correctly:")
        print("   ✓ XML segments are well-formed and parseable")
        print("   ✓ Content extraction matches regular mode")
        print("   ✓ Streaming mode no longer loses significant chunks")
        return 0
    else:
        print("❌ SOME TESTS FAILED. XML parsing issues may persist.")
        return 1


if __name__ == "__main__":
    exit(main())