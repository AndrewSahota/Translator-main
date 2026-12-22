from __future__ import annotations

import base64
from io import BytesIO

from docx import Document

from src.chunking.docx_chunker import DocxChunker
from src.models.chunk import ChunkType

_IMAGE_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII="
)


def _image_stream() -> BytesIO:
    stream = BytesIO(base64.b64decode(_IMAGE_BASE64))
    stream.seek(0)
    return stream


def test_long_paragraph_split_creates_metadata_and_children() -> None:
    document = Document()
    sentence = "This is a moderately long sentence intended to trigger paragraph splitting. "
    document.add_paragraph(sentence * 200)

    chunker = DocxChunker()
    chunks, manifest = chunker.chunk_with_manifest(document)

    parent_id = "body.paragraph[0]"
    parent_chunk = manifest.by_id(parent_id)
    assert parent_chunk.chunk_type is ChunkType.METADATA
    split_meta = parent_chunk.metadata["split"]
    assert split_meta["count"] > 1
    assert split_meta["strategy"] in {"sentence", "hard"}
    assert parent_chunk.metadata["translatable"] is False

    child_ids = manifest.children_of(parent_chunk.chunk_id)
    assert len(child_ids) == split_meta["count"]

    for child_id in child_ids:
        child_chunk = manifest.by_id(child_id)
        assert child_chunk.chunk_type is ChunkType.PARAGRAPH
        assert child_chunk.metadata["translatable"] is True
        assert child_chunk.metadata["split"]["parent_id"] == parent_chunk.chunk_id
        assert child_chunk.metadata["split"]["index"] is not None
        assert len(child_chunk.text) <= DocxChunker.MAX_PARAGRAPH_CHARS

    # Ensure the chunk list includes the metadata chunk followed by its children.
    parent_index = chunks.index(parent_chunk)
    assert all(
        chunks.index(manifest.by_id(child_id)) > parent_index for child_id in child_ids
    )


def test_table_chunk_rendered_as_markdown_and_manifest_links_children() -> None:
    document = Document()
    table = document.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "Header 1"
    table.rows[0].cells[1].text = "Header 2"
    table.rows[1].cells[0].text = "Value 1"
    table.rows[1].cells[1].text = "Value 2"

    chunker = DocxChunker()
    chunks, manifest = chunker.chunk_with_manifest(document)

    table_chunk = next(chunk for chunk in chunks if chunk.chunk_type is ChunkType.TABLE)
    lines = table_chunk.text.splitlines()
    assert lines[0].startswith("| Header 1")
    assert lines[1].startswith("| ---")
    assert "| Value 1" in lines[2]
    assert table_chunk.metadata["render_format"] == "gfm_table"

    child_ids = manifest.children_of(table_chunk.chunk_id)
    assert child_ids
    # The direct children are METADATA chunks for cell containers
    assert len(child_ids) == 4  # 2x2 table = 4 cells
    
    # Find all TABLE_CELL chunks (should be grandchildren of the table)
    all_table_cell_chunks = [chunk for chunk in chunks if chunk.chunk_type == ChunkType.TABLE_CELL]
    assert len(all_table_cell_chunks) == 4  # 2x2 table = 4 TABLE_CELL chunks
    
    # Verify TABLE_CELL chunks have correct properties
    for cell_chunk in all_table_cell_chunks:
        assert cell_chunk.metadata["translatable"] is True
        assert cell_chunk.metadata["source_location"].startswith("body.table[0].row")


def test_image_chunk_marked_non_translatable_and_linked_to_parent() -> None:
    document = Document()
    document.add_paragraph("Prelude text")
    image_paragraph = document.add_paragraph("Image container")
    image_paragraph.add_run().add_picture(_image_stream())

    chunker = DocxChunker()
    chunks, manifest = chunker.chunk_with_manifest(document)

    image_chunk = next(chunk for chunk in chunks if chunk.chunk_type is ChunkType.IMAGE)
    assert image_chunk.metadata["translatable"] is False
    assert image_chunk.metadata["skip_reason"] == "non_text_element"

    parent_id = manifest.parent_of(image_chunk.chunk_id)
    assert parent_id is not None
    parent_chunk = manifest.by_id(parent_id)
    assert parent_chunk.chunk_type is ChunkType.PARAGRAPH
    assert parent_chunk.metadata["source_location"] == "body.paragraph[1]"


def test_chunker_handles_malformed_document_gracefully() -> None:
    """Test that chunker handles malformed documents without crashing."""
    import pytest
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata
    
    # Create a malformed load result with None elements
    malformed_result = DocumentLoadResult(
        document=Document(),
        elements=None,
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    result = chunker.chunk_document(malformed_result)
    
    # Should return empty result gracefully
    assert result.chunks == []
    assert result.manifest.chunks == []


def test_chunker_handles_element_processing_errors() -> None:
    """Test that chunker continues processing when individual elements fail."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, ParagraphElement, ElementKind
    from unittest.mock import Mock, patch
    
    # Create elements where one will cause an error
    good_element = ParagraphElement(
        kind=ElementKind.PARAGRAPH,
        location=["body", "paragraph[0]"],
        text="Good paragraph",
        metadata={}
    )
    
    # Create a bad element that will cause an error when processed
    # Make it a ParagraphElement but with problematic metadata access
    bad_element = ParagraphElement(
        kind=ElementKind.PARAGRAPH,
        location=["body", "paragraph[1]"],
        text="Bad paragraph",
        metadata={}  # Start with valid metadata
    )
    # Replace metadata with a mock that will fail
    bad_element.metadata = Mock(side_effect=AttributeError("Simulated metadata error"))
    
    load_result = DocumentLoadResult(
        document=Document(),
        elements=[good_element, bad_element],
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    with patch('src.chunking.docx_chunker.LOGGER') as mock_logger:
        result = chunker.chunk_document(load_result)
        
        # Should have processed the good element despite the bad one
        assert len(result.chunks) >= 1
        assert any(chunk.text == "Good paragraph" for chunk in result.chunks)
        
        # Should have logged error for the bad element
        mock_logger.error.assert_called()


def test_chunker_handles_none_metadata_gracefully() -> None:
    """Test that chunker handles elements with None metadata."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, ParagraphElement, ElementKind
    
    # Create element with None metadata
    element_with_none_metadata = ParagraphElement(
        kind=ElementKind.PARAGRAPH,
        location=["body", "paragraph[0]"],
        text="Test paragraph",
        metadata=None  # Explicitly None
    )
    
    load_result = DocumentLoadResult(
        document=Document(),
        elements=[element_with_none_metadata],
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    result = chunker.chunk_document(load_result)
    
    # Should handle None metadata gracefully
    assert len(result.chunks) >= 1
    chunk = next(chunk for chunk in result.chunks if chunk.text == "Test paragraph")
    assert chunk.metadata is not None
    assert chunk.metadata.get("element_kind") is not None


def test_chunker_handles_missing_chunk_attributes() -> None:
    """Test that chunker handles chunks with missing or None attributes."""
    from src.models.chunk import Chunk, ChunkType
    from unittest.mock import patch
    
    # Create a chunk with some None attributes
    chunk_with_missing_attrs = Chunk(
        id="test.chunk",
        text="Test text",
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name=None,  # None style name
        metadata=None,    # None metadata
        hierarchy_path=None  # None hierarchy path
    )
    
    chunker = DocxChunker()
    
    # Test that _should_emit_paragraph_target handles None metadata
    # Note: Chunk class converts None metadata to {} automatically
    result = chunker._should_emit_paragraph_target(chunk_with_missing_attrs)
    # Empty metadata dict defaults to translatable=True, so method returns True
    assert result is True  # Empty metadata defaults to translatable
    
    # Test stream_chunk_targets with chunks having None metadata
    document = Document()
    document.add_paragraph("Test")
    
    with patch.object(chunker, 'chunk_document') as mock_chunk:
        from src.chunking.docx_chunker import ChunkingResult
        from src.models.chunk import ChunkManifest
        
        mock_chunk.return_value = ChunkingResult(
            chunks=[chunk_with_missing_attrs],
            manifest=ChunkManifest(chunks=[], parents={}, children={}),
            document_metadata=None
        )
        
        # Should handle None metadata gracefully and skip the chunk
        targets = list(chunker.stream_chunk_targets(document))
        assert len(targets) == 0  # Should skip chunks with None metadata


def test_chunker_handles_invalid_source_location() -> None:
    """Test that chunker handles chunks with invalid source_location metadata."""
    from src.models.chunk import Chunk, ChunkType
    from unittest.mock import patch
    
    test_cases = [
        {"source_location": None},  # None value
        {"source_location": ""},    # Empty string
        {"source_location": "   "}, # Whitespace only
        {"source_location": 123},   # Non-string type
        {}                          # Missing key entirely
    ]
    
    chunker = DocxChunker()
    document = Document()
    document.add_paragraph("Test")
    
    for invalid_metadata in test_cases:
        chunk_with_invalid_location = Chunk(
            id="test.chunk",
            text="Test text",
            chunk_type=ChunkType.PARAGRAPH,
            location_path=("body", "paragraph[0]"),
            style_name="Normal",
            metadata=invalid_metadata,
            hierarchy_path=("body", "paragraph[0]")
        )
        
        with patch.object(chunker, 'chunk_document') as mock_chunk:
            from src.chunking.docx_chunker import ChunkingResult
            from src.models.chunk import ChunkManifest
            
            mock_chunk.return_value = ChunkingResult(
                chunks=[chunk_with_invalid_location],
                manifest=ChunkManifest(chunks=[], parents={}, children={}),
                document_metadata=None
            )
            
            # Should handle invalid source_location gracefully and skip the chunk
            targets = list(chunker.stream_chunk_targets(document))
            assert len(targets) == 0, f"Failed for metadata: {invalid_metadata}"


def test_chunker_handles_element_with_none_children() -> None:
    """Test that chunker handles elements with None children attribute."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, TableCellElement, ElementKind
    
    # Create a table cell element with None children
    cell_element = TableCellElement(
        kind=ElementKind.TABLE_CELL,
        location=["body", "table[0]", "row[0]", "cell[0]"],
        text="Cell text",
        row_index=0,
        column_index=0,
        grid_span=1,
        vertical_merge=None,
        metadata={},
        children=None  # Explicitly None
    )
    
    load_result = DocumentLoadResult(
        document=Document(),
        elements=[cell_element],
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    result = chunker.chunk_document(load_result)
    
    # Should handle None children gracefully
    assert len(result.chunks) >= 1
    # Find the cell chunk
    cell_chunk = next((chunk for chunk in result.chunks
                      if chunk.chunk_type == ChunkType.METADATA and
                         chunk.metadata and chunk.metadata.get("role") == "table_cell"), None)
    assert cell_chunk is not None
    assert cell_chunk.text == "Cell text"


def test_chunker_handles_image_element_errors() -> None:
    """Test that chunker handles errors when processing image elements."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, ImageElement, ElementKind
    from unittest.mock import Mock, patch
    
    # Create an image element with problematic descriptor
    problematic_descriptor = Mock()
    problematic_descriptor.some_attr = "value"
    # Make asdict fail on this descriptor
    
    image_element = ImageElement(
        kind=ElementKind.IMAGE,
        location=["body", "paragraph[0]", "run[0]", "image[0]"],
        descriptor=problematic_descriptor,
        metadata={}
    )
    
    load_result = DocumentLoadResult(
        document=Document(),
        elements=[image_element],
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    
    # Mock asdict to fail
    with patch('dataclasses.asdict', side_effect=ValueError("Cannot convert descriptor")):
        result = chunker.chunk_document(load_result)
        
        # Should still create an image chunk despite the error
        assert len(result.chunks) >= 1
        image_chunk = next(chunk for chunk in result.chunks if chunk.chunk_type == ChunkType.IMAGE)
        assert image_chunk.metadata["translatable"] is False
        assert image_chunk.metadata["skip_reason"] == "non_text_element"


def test_chunker_critical_error_recovery() -> None:
    """Test that chunker recovers from critical errors and returns minimal result."""
    from unittest.mock import Mock, patch
    
    # Create a chunker that will fail completely
    chunker = DocxChunker()
    
    with patch.object(chunker, '_ensure_load_result', side_effect=RuntimeError("Critical failure")):
        result = chunker.chunk_document(Document())
        
        # Should return empty result instead of crashing
        assert result.chunks == []
        assert result.manifest.chunks == []
        assert result.document_metadata is None


def test_chunker_handles_missing_location_in_elements() -> None:
    """Test that chunker handles elements with missing or None location."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, ParagraphElement, ElementKind
    
    # Create element with None location
    element_with_none_location = ParagraphElement(
        kind=ElementKind.PARAGRAPH,
        location=None,  # None location
        text="Test paragraph",
        metadata={}
    )
    
    # Create element with empty location
    element_with_empty_location = ParagraphElement(
        kind=ElementKind.PARAGRAPH,
        location=[],  # Empty location
        text="Another paragraph",
        metadata={}
    )
    
    load_result = DocumentLoadResult(
        document=Document(),
        elements=[element_with_none_location, element_with_empty_location],
        metadata=DocumentMetadata()
    )
    
    chunker = DocxChunker()
    result = chunker.chunk_document(load_result)
    
    # Should handle None/empty locations gracefully by skipping invalid elements
    # Since both elements have invalid locations, no chunks should be created
    assert len(result.chunks) == 0


def test_chunker_paragraph_splitting_edge_cases() -> None:
    """Test paragraph splitting with edge cases like empty text and very short text."""
    from src.io.document_elements import DocumentLoadResult, DocumentMetadata, ParagraphElement, ElementKind
    
    # Test cases for paragraph splitting
    test_cases = [
        ("", "empty text"),
        ("   ", "whitespace only"),
        ("A", "single character"),
        ("A" * (DocxChunker.MAX_PARAGRAPH_CHARS + 1), "exceeds max but no sentence boundaries"),
    ]
    
    chunker = DocxChunker()
    
    for text, description in test_cases:
        element = ParagraphElement(
            kind=ElementKind.PARAGRAPH,
            location=["body", "paragraph[0]"],
            text=text,
            metadata={}
        )
        
        load_result = DocumentLoadResult(
            document=Document(),
            elements=[element],
            metadata=DocumentMetadata()
        )
        
        result = chunker.chunk_document(load_result)
        
        # Should handle all edge cases without errors
        assert len(result.chunks) >= 0, f"Failed for case: {description}"
        
        if text.strip():  # Non-empty text should create at least one chunk
            assert any(chunk.text for chunk in result.chunks), f"No text chunks for case: {description}"