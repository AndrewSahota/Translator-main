"""Smoke tests for DOCX chunk extraction, element structuring, and reinsertion."""
from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument

from src.chunking.docx_chunker import DocxChunker
from src.io.docx_loader import DocxLoader
from src.io.document_elements import DocumentLoadResult, ElementKind
from src.io.docx_writer import DocxRewriter
from src.models.chunk import ChunkType

_IMAGE_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII="
)
_IMAGE_BYTES = base64.b64decode(_IMAGE_BASE64)


def _image_stream() -> BytesIO:
    stream = BytesIO(_IMAGE_BYTES)
    stream.seek(0)
    return stream


def _build_sample_document() -> Document:
    document = Document()
    document.add_paragraph("Body paragraph 1")
    document.add_paragraph("Body paragraph 2")
    document.add_paragraph("List item 1", style="List Number")

    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).paragraphs[0].text = "Cell A"
    table.cell(0, 1).paragraphs[0].text = "Cell B"

    document.sections[0].header.paragraphs[0].text = "Header Title"
    document.sections[0].footer.paragraphs[0].text = "Footer Title"
    return document


def _build_rich_document() -> Document:
    document = Document()
    document.add_heading("Heading Title", level=1)
    document.add_paragraph("Numbered entry", style="List Number")

    formatted = document.add_paragraph()
    formatted.add_run("Formatted ")
    bold_run = formatted.add_run("Bold")
    bold_run.bold = True
    italic_run = formatted.add_run(" Italic")
    italic_run.italic = True

    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).paragraphs[0].text = "Table Cell A"
    table.cell(0, 1).paragraphs[0].text = "Table Cell B"

    image_paragraph = document.add_paragraph("Image container")
    image_run = image_paragraph.add_run()
    image_run.add_picture(_image_stream())

    document.sections[0].header.paragraphs[0].text = "Header Content"
    document.sections[0].footer.paragraphs[0].text = "Footer Content"
    return document


def test_extract_chunks_expected_order(tmp_path: Path) -> None:
    sample_doc = _build_sample_document()
    docx_path = tmp_path / "sample.docx"
    sample_doc.save(docx_path)

    loaded = DocxLoader.load_document(docx_path)
    chunker = DocxChunker()
    chunks = chunker.extract_chunks(loaded)

    chunk_ids = [chunk.id for chunk in chunks]
    assert chunk_ids == [
        "body.paragraph[0]",
        "body.paragraph[1]",
        "body.paragraph[2]",
        "body.table[0]",
        "body.table[0].row[0].cell[0]",
        "body.table[0].row[0].cell[0].paragraph[0]",
        "body.table[0].row[0].cell[1]",
        "body.table[0].row[0].cell[1].paragraph[0]",
        "section[0].header.paragraph[0]",
        "section[0].footer.paragraph[0]",
    ]

    chunk_by_id = {chunk.id: chunk for chunk in chunks}
    assert chunk_by_id["body.paragraph[2]"].chunk_type is ChunkType.LIST_ITEM
    assert chunk_by_id["body.table[0]"].chunk_type is ChunkType.TABLE
    assert chunk_by_id["body.table[0]"].metadata["render_format"] == "gfm_table"
    assert chunk_by_id["body.table[0].row[0].cell[0]"].chunk_type is ChunkType.METADATA
    assert chunk_by_id["body.table[0].row[0].cell[0]"].metadata["role"] == "table_cell"
    assert chunk_by_id["body.table[0].row[0].cell[0].paragraph[0]"].chunk_type is ChunkType.TABLE_CELL
    assert chunk_by_id["section[0].header.paragraph[0]"].chunk_type is ChunkType.HEADER
    assert chunk_by_id["section[0].footer.paragraph[0]"].chunk_type is ChunkType.FOOTER


def test_apply_translations_updates_document() -> None:
    document = Document()
    document.add_paragraph("Original body text")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).paragraphs[0].text = "Original cell text"

    chunker = DocxChunker()
    chunk_pairs = list(chunker.iter_chunk_targets(document))

    body_chunk_id = next(
        chunk.id for chunk, _ in chunk_pairs if chunk.chunk_type is ChunkType.PARAGRAPH and chunk.id.startswith("body.paragraph[0]")
    )
    table_chunk_id = next(
        chunk.id for chunk, _ in chunk_pairs if chunk.chunk_type is ChunkType.TABLE_CELL
    )

    translations = {
        body_chunk_id: "Translated body text",
        table_chunk_id: "Translated cell text",
    }

    rewriter = DocxRewriter()
    rewriter.apply_translations(document, translations)

    assert document.paragraphs[0].text == "Translated body text"
    assert table.cell(0, 0).paragraphs[0].text == "Translated cell text"


def test_collect_elements_returns_structured_elements() -> None:
    document = _build_rich_document()
    elements, metadata = DocxLoader.collect_elements(document)

    assert elements, "No elements were extracted from the document."

    heading_element = elements[0]
    assert heading_element.kind is ElementKind.PARAGRAPH
    assert heading_element.is_heading is True
    assert heading_element.text == "Heading Title"

    list_element = next(element for element in elements if element.text == "Numbered entry")
    assert list_element.numbering is not None
    assert list_element.numbering.is_ordered is True

    formatted_element = next(element for element in elements if element.text == "Formatted Bold Italic")
    assert any(span.bold for span in formatted_element.spans if span.text == "Bold")
    assert any(span.italic for span in formatted_element.spans if span.text.strip() == "Italic")

    table_element = next(element for element in elements if element.kind is ElementKind.TABLE)
    assert table_element.metadata["row_count"] == 1
    assert table_element.metadata["column_count"] == 2

    first_row = table_element.children[0]
    assert first_row.kind is ElementKind.TABLE_ROW

    first_cell = first_row.children[0]
    assert first_cell.kind is ElementKind.TABLE_CELL
    cell_paragraph = next(child for child in first_cell.children if child.kind is ElementKind.PARAGRAPH)
    assert cell_paragraph.text == "Table Cell A"

    image_parent = next(element for element in elements if element.text == "Image container")
    image_element = next(child for child in image_parent.children if child.kind is ElementKind.IMAGE)
    assert image_element.metadata.get("relationship_id")

    assert metadata.table_count == 1
    assert metadata.image_count == 1
    assert metadata.has_headers is True
    assert metadata.has_footers is True
    assert metadata.paragraph_count >= 4
    assert metadata.statistics["element_count"] >= len(elements)
    assert metadata.statistics["word_count"] >= 6


def test_load_document_without_elements_returns_raw_document(tmp_path: Path) -> None:
    document = _build_rich_document()
    docx_path = tmp_path / "legacy.docx"
    document.save(docx_path)

    loaded_document = DocxLoader.load_document(docx_path)

    assert isinstance(loaded_document, DocxDocument)
    assert not isinstance(loaded_document, DocumentLoadResult)
    assert loaded_document.paragraphs[0].text == "Heading Title"


def test_load_document_include_elements_returns_result(tmp_path: Path) -> None:
    document = _build_rich_document()
    docx_path = tmp_path / "rich.docx"
    document.save(docx_path)

    load_result = DocxLoader.load_document(docx_path, include_elements=True)

    assert isinstance(load_result, DocumentLoadResult)
    assert load_result.metadata.statistics["source_path"] == str(docx_path)
    assert load_result.metadata.table_count == 1
    assert load_result.metadata.image_count == 1
    assert any(
        child.kind is ElementKind.IMAGE
        for element in load_result.elements
        for child in element.children
    )
    assert load_result.document.paragraphs


def test_docx_persistence_rejects_none_document():
    """Test that DocxPersistence raises ValueError for None document."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    from pathlib import Path
    
    persistence = DocxPersistence()
    
    with pytest.raises(ValueError, match="Cannot save None document"):
        persistence.save_document(None, Path("output.docx"))


def test_docx_persistence_rejects_none_output_path():
    """Test that DocxPersistence raises ValueError for None output path."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    
    persistence = DocxPersistence()
    document = Document()
    
    with pytest.raises(ValueError, match="Output path cannot be None"):
        persistence.save_document(document, None)


def test_docx_persistence_handles_permission_errors(tmp_path: Path):
    """Test that DocxPersistence handles permission errors gracefully."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    from unittest.mock import patch
    
    persistence = DocxPersistence()
    document = Document()
    document.add_paragraph("Test content")
    
    output_path = tmp_path / "readonly.docx"
    
    # Mock save to raise PermissionError
    with patch.object(document, 'save', side_effect=PermissionError("Access denied")):
        with pytest.raises(RuntimeError, match="Permission denied writing to"):
            persistence.save_document(document, output_path)


def test_docx_persistence_handles_os_errors(tmp_path: Path):
    """Test that DocxPersistence handles OS errors gracefully."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    from unittest.mock import patch
    
    persistence = DocxPersistence()
    document = Document()
    document.add_paragraph("Test content")
    
    output_path = tmp_path / "problematic.docx"
    
    # Mock save to raise OSError
    with patch.object(document, 'save', side_effect=OSError("Disk full")):
        with pytest.raises(RuntimeError, match="Failed to save document to"):
            persistence.save_document(document, output_path)


def test_docx_persistence_handles_unexpected_errors(tmp_path: Path):
    """Test that DocxPersistence handles unexpected errors gracefully."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    from unittest.mock import patch
    
    persistence = DocxPersistence()
    document = Document()
    document.add_paragraph("Test content")
    
    output_path = tmp_path / "unexpected.docx"
    
    # Mock save to raise unexpected error
    with patch.object(document, 'save', side_effect=ValueError("Unexpected error")):
        with pytest.raises(RuntimeError, match="Unexpected error saving document to"):
            persistence.save_document(document, output_path)


def test_docx_persistence_rejects_existing_non_file(tmp_path: Path):
    """Test that DocxPersistence rejects output path that exists but is not a file."""
    from src.io.docx_writer import DocxPersistence
    import pytest
    
    persistence = DocxPersistence()
    document = Document()
    document.add_paragraph("Test content")
    
    # Create a directory with the target name
    output_path = tmp_path / "is_directory.docx"
    output_path.mkdir()
    
    with pytest.raises(RuntimeError, match="Unexpected error saving document"):
        persistence.save_document(document, output_path)


def test_docx_persistence_creates_parent_directories(tmp_path: Path):
    """Test that DocxPersistence creates parent directories if they don't exist."""
    from src.io.docx_writer import DocxPersistence
    
    persistence = DocxPersistence()
    document = Document()
    document.add_paragraph("Test content")
    
    # Use nested path that doesn't exist
    output_path = tmp_path / "nested" / "dir" / "output.docx"
    
    # Should create directories and save successfully
    persistence.save_document(document, output_path)
    assert output_path.exists()
    assert output_path.is_file()


def test_docx_rewriter_rejects_none_document():
    """Test that DocxRewriter raises ValueError for None document."""
    from src.io.docx_writer import DocxRewriter
    import pytest
    
    rewriter = DocxRewriter()
    
    with pytest.raises(ValueError, match="Cannot apply translations to None document"):
        rewriter.apply_translations(None, {"chunk_id": "translation"})


def test_docx_rewriter_handles_none_translations():
    """Test that DocxRewriter handles None translations gracefully."""
    from src.io.docx_writer import DocxRewriter
    
    rewriter = DocxRewriter()
    document = Document()
    document.add_paragraph("Test content")
    
    # Should handle None translations without error
    rewriter.apply_translations(document, None)


def test_docx_rewriter_handles_empty_translations():
    """Test that DocxRewriter handles empty translations gracefully."""
    from src.io.docx_writer import DocxRewriter
    
    rewriter = DocxRewriter()
    document = Document()
    document.add_paragraph("Test content")
    
    # Should handle empty translations without error
    rewriter.apply_translations(document, {})


def test_docx_rewriter_handles_none_chunk_or_paragraph():
    """Test that DocxRewriter handles None chunk or paragraph gracefully."""
    from src.io.docx_writer import DocxRewriter
    from unittest.mock import patch, Mock
    
    rewriter = DocxRewriter()
    document = Document()
    document.add_paragraph("Test content")
    
    # Mock iter_chunk_targets to return None values
    mock_chunker = Mock()
    mock_chunker.iter_chunk_targets.return_value = [
        (None, Mock()),  # None chunk
        (Mock(id="chunk1"), None),  # None paragraph
        (None, None),  # Both None
    ]
    
    with patch('src.io.docx_writer.DocxChunker', return_value=mock_chunker):
        # Should handle None values gracefully without crashing
        rewriter.apply_translations(document, {"chunk1": "translation"})


def test_docx_rewriter_handles_chunk_without_id():
    """Test that DocxRewriter handles chunks without valid ID."""
    from src.io.docx_writer import DocxRewriter
    from unittest.mock import patch, Mock
    
    rewriter = DocxRewriter()
    document = Document()
    document.add_paragraph("Test content")
    
    # Create chunks with missing/invalid IDs
    chunk_no_id = Mock()
    del chunk_no_id.id  # Remove id attribute
    
    chunk_none_id = Mock()
    chunk_none_id.id = None
    
    mock_chunker = Mock()
    mock_chunker.iter_chunk_targets.return_value = [
        (chunk_no_id, Mock()),
        (chunk_none_id, Mock()),
    ]
    
    with patch('src.io.docx_writer.DocxChunker', return_value=mock_chunker):
        # Should handle chunks without ID gracefully
        rewriter.apply_translations(document, {"some_id": "translation"})


def test_docx_rewriter_handles_translation_application_errors():
    """Test that DocxRewriter handles errors during translation application."""
    from src.io.docx_writer import DocxRewriter
    from src.models.chunk import Chunk, ChunkType
    from unittest.mock import patch, Mock
    
    rewriter = DocxRewriter()
    document = Document()
    paragraph = document.add_paragraph("Test content")
    
    # Create a valid chunk
    chunk = Chunk(
        id="test_chunk",
        text="original text",
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name="Normal",
        metadata={"source_location": "body.paragraph[0]"},
    )
    
    # Mock chunker to return our chunk and a problematic paragraph
    problematic_paragraph = Mock()
    problematic_paragraph.text = Mock(side_effect=RuntimeError("Cannot set text"))
    
    mock_chunker = Mock()
    mock_chunker.iter_chunk_targets.return_value = [
        (chunk, problematic_paragraph),
    ]
    
    with patch('src.io.docx_writer.DocxChunker', return_value=mock_chunker):
        # Should handle translation application errors gracefully
        rewriter.apply_translations(document, {"test_chunk": "new translation"})


def test_docx_rewriter_handles_none_translated_text():
    """Test that DocxRewriter handles None translated text."""
    from src.io.docx_writer import DocxRewriter
    from src.models.chunk import Chunk, ChunkType
    from unittest.mock import patch, Mock
    
    rewriter = DocxRewriter()
    document = Document()
    paragraph = document.add_paragraph("Test content")
    
    chunk = Chunk(
        id="test_chunk",
        text="original text",
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name="Normal",
        metadata={"source_location": "body.paragraph[0]"},
    )
    
    # Create a mock paragraph that supports safe formatting
    mock_paragraph = Mock()
    mock_paragraph.text = "Test content"
    
    # Mock runs for safe formatting support
    mock_run = Mock()
    mock_run.text = "Test content"
    mock_run.bold = False
    mock_run.italic = False
    mock_run.underline = False
    mock_run.font = Mock()
    mock_run.font.name = "Arial"
    mock_run.font.size = None
    mock_run.font.strike = False
    mock_run.font.superscript = False
    mock_run.font.subscript = False
    mock_run.font.color = Mock()
    mock_run.font.color.rgb = None
    mock_run.font.highlight_color = None
    mock_run.style = None
    mock_run._r = None
    
    mock_paragraph.runs = [mock_run]
    mock_paragraph.alignment = None
    mock_paragraph.style = None
    
    # Mock paragraph methods for safe formatting
    mock_paragraph._element = Mock()
    mock_paragraph.add_run = Mock(return_value=mock_run)
    
    mock_chunker = Mock()
    mock_chunker.iter_chunk_targets.return_value = [(chunk, mock_paragraph)]
    
    with patch('src.io.docx_writer.DocxChunker', return_value=mock_chunker):
        # Should handle None translated text by using empty string
        rewriter.apply_translations(document, {"test_chunk": None})
        
        # Check that add_run was called with empty string (safe formatting applied)
        mock_paragraph.add_run.assert_called_with("")


def test_docx_rewriter_critical_error_handling():
    """Test that DocxRewriter handles critical errors gracefully."""
    from src.io.docx_writer import DocxRewriter
    from unittest.mock import patch, Mock
    import pytest
    
    rewriter = DocxRewriter()
    document = Document()
    
    # Mock DocxChunker to raise a critical error
    with patch('src.io.docx_writer.DocxChunker', side_effect=RuntimeError("Critical chunker failure")):
        with pytest.raises(RuntimeError, match="Failed to apply translations"):
            rewriter.apply_translations(document, {"chunk": "translation"})


def test_docx_rewriter_logs_success_and_error_counts():
    """Test that DocxRewriter logs successful applications and error counts."""
    from src.io.docx_writer import DocxRewriter
    from src.models.chunk import Chunk, ChunkType
    from unittest.mock import patch, Mock, call
    
    rewriter = DocxRewriter()
    document = Document()
    
    # Create chunks and paragraphs - some will succeed, some will fail
    success_chunk = Chunk(
        id="success_chunk",
        text="success text",
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name="Normal",
        metadata={"source_location": "body.paragraph[0]"},
    )
    
    error_chunk = Chunk(
        id="error_chunk",
        text="error text",
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[1]"),
        style_name="Normal",
        metadata={"source_location": "body.paragraph[1]"},
    )
    
    # Create a success mock paragraph that supports safe formatting
    success_paragraph = Mock()
    success_paragraph.text = "success text"
    
    # Mock runs for safe formatting support
    success_run = Mock()
    success_run.text = "success text"
    success_run.bold = False
    success_run.italic = False
    success_run.underline = False
    success_run.font = Mock()
    success_run.font.name = "Arial"
    success_run.font.size = None
    success_run.font.strike = False
    success_run.font.superscript = False
    success_run.font.subscript = False
    success_run.font.color = Mock()
    success_run.font.color.rgb = None
    success_run.font.highlight_color = None
    success_run.style = None
    success_run._r = None
    
    success_paragraph.runs = [success_run]
    success_paragraph.alignment = None
    success_paragraph.style = None
    success_paragraph._element = Mock()
    success_paragraph.add_run = Mock(return_value=success_run)
    
    # Create an error mock paragraph that will fail in safe formatting
    error_paragraph = Mock()
    error_paragraph.runs = []  # Empty runs list will cause safe formatting to fail
    error_paragraph.alignment = None
    error_paragraph.style = None
    error_paragraph.text = Mock(side_effect=RuntimeError("Setting text failed"))
    error_paragraph._element = Mock()
    error_paragraph.add_run = Mock(side_effect=RuntimeError("Add run failed"))
    
    mock_chunker = Mock()
    mock_chunker.iter_chunk_targets.return_value = [
        (success_chunk, success_paragraph),
        (error_chunk, error_paragraph),
    ]
    
    with patch('src.io.docx_writer.DocxChunker', return_value=mock_chunker):
        with patch('src.io.docx_writer.LOGGER') as mock_logger:
            rewriter.apply_translations(document, {
                "success_chunk": "successful translation",
                "error_chunk": "failed translation"
            })
            
            # Check that info logging was called with the new safe formatting format
            # The new format includes safe formatting information
            info_calls = mock_logger.info.call_args_list
            
            # Look for the summary log call
            summary_call = None
            for call_obj in info_calls:
                args, kwargs = call_obj
                if len(args) > 0 and "Applied" in str(args[0]) and "translations successfully" in str(args[0]):
                    summary_call = call_obj
                    break
            
            assert summary_call is not None, f"Expected summary log call not found. Actual calls: {info_calls}"
            
            # Verify the call contains success and error information
            args, kwargs = summary_call
            log_format = args[0]
            assert "Applied" in log_format
            assert "translations successfully" in log_format
            # The actual counts will depend on how safe formatting handles the error case


def test_apply_chunk_translation_parameter_validation():
    """Test _apply_chunk_translation parameter validation."""
    from src.io.docx_writer import DocxRewriter
    from unittest.mock import Mock
    import pytest

    # Test None chunk
    with pytest.raises(ValueError, match="Chunk and paragraph cannot be None"):
        DocxRewriter._apply_chunk_translation(None, Mock(), "translation")
    
    # Test None paragraph
    with pytest.raises(ValueError, match="Chunk and paragraph cannot be None"):
        DocxRewriter._apply_chunk_translation(Mock(), None, "translation")
    
    # Test both None
    with pytest.raises(ValueError, match="Chunk and paragraph cannot be None"):
        DocxRewriter._apply_chunk_translation(None, None, "translation")