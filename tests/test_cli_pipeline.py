from __future__ import annotations

import json
import pytest
from pathlib import Path
from typing import Mapping, Optional

from docx import Document

from src.chunking.docx_chunker import DocxChunker
from src.cli import main
from src.io.docx_loader import DocxLoader
from src.io.docx_writer import DocxPersistence, DocxRewriter
from src.pipeline import TranslationPipeline


class StubTranslationService:
    """Simple stand-in for the ChunkTranslationService used in pipeline tests."""

    def __init__(self, chunker: DocxChunker) -> None:
        self._chunker = chunker
        self.calls: list[Optional[Mapping[str, str]]] = []

    def translate_document(
        self,
        document: Document,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> Mapping[str, str]:
        self.calls.append(glossary)
        chunks = self._chunker.extract_chunks(document)
        return {chunk.id: f"Translated::{chunk.text}" for chunk in chunks}


def test_translation_pipeline_run(tmp_path: Path) -> None:
    source_doc = Document()
    source_doc.add_paragraph("Hello body")
    input_path = tmp_path / "source.docx"
    source_doc.save(input_path)

    chunker = DocxChunker()
    translation_service = StubTranslationService(chunker)
    pipeline = TranslationPipeline(
        loader=DocxLoader(),
        chunker=chunker,
        translation_service=translation_service,
        rewriter=DocxRewriter(),
        persistence=DocxPersistence(),
    )

    glossary = {"Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"}
    output_path = pipeline.run(input_path, glossary=glossary)

    assert output_path.exists()
    assert output_path.name == "source_translated.docx"

    translated_doc = Document(str(output_path))
    assert translated_doc.paragraphs[0].text == "Translated::Hello body"
    assert translation_service.calls == [glossary]


class StubPipeline:
    """Stand-in pipeline for CLI tests, avoiding real translation work."""

    def __init__(self) -> None:
        self.calls: list[tuple[Path, Path, Optional[Mapping[str, str]]]] = []

    def run(
        self,
        input_path: Path,
        output_path: Optional[Path] = None,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> Path:
        resolved_output = Path(output_path) if output_path else Path(input_path).with_name(
            f"{Path(input_path).stem}_cli.docx"
        )
        resolved_output.parent.mkdir(parents=True, exist_ok=True)
        resolved_output.write_text("stub output", encoding="utf-8")
        self.calls.append((Path(input_path), resolved_output, glossary))
        return resolved_output


def test_cli_main_invokes_pipeline_and_prints_output(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    input_doc = tmp_path / "input.docx"
    doc = Document()
    doc.add_paragraph("CLI Body")
    doc.save(input_doc)

    output_doc = tmp_path / "output.docx"
    glossary_path = tmp_path / "glossary.json"
    glossary_data = {"term": "translation"}
    glossary_path.write_text(json.dumps(glossary_data), encoding="utf-8")

    stub_pipeline = StubPipeline()
    monkeypatch.setattr("src.cli.build_pipeline", lambda: stub_pipeline)

    result_path = main(
        [
            "--input",
            str(input_doc),
            "--output",
            str(output_doc),
            "--glossary",
            str(glossary_path),
            "--log-level",
            "warning",
        ]
    )

    captured = capsys.readouterr()
    assert captured.out.strip() == str(output_doc)
    assert result_path == output_doc
    assert stub_pipeline.calls == [(input_doc, output_doc, {"term": "translation"})]
    assert output_doc.exists()


def test_validate_docx_file_rejects_non_docx_extensions(tmp_path: Path) -> None:
    """Test that _validate_docx_file rejects files with non-.docx extensions."""
    from src.cli import _validate_docx_file
    import argparse
    
    # Create files with invalid extensions
    txt_file = tmp_path / "document.txt"
    txt_file.write_text("test content")
    
    pdf_file = tmp_path / "document.pdf"
    pdf_file.write_bytes(b"fake pdf content")
    
    doc_file = tmp_path / "document.doc"
    doc_file.write_bytes(b"fake doc content")
    
    # Test various invalid extensions
    for invalid_file in [txt_file, pdf_file, doc_file]:
        with pytest.raises(argparse.ArgumentTypeError, match="must have .docx extension"):
            _validate_docx_file(str(invalid_file))


def test_validate_docx_file_rejects_non_existent_files() -> None:
    """Test that _validate_docx_file rejects non-existent files."""
    from src.cli import _validate_docx_file
    import argparse
    
    with pytest.raises(argparse.ArgumentTypeError, match="does not exist"):
        _validate_docx_file("/non/existent/path.docx")


def test_validate_docx_file_rejects_directories(tmp_path: Path) -> None:
    """Test that _validate_docx_file rejects directories."""
    from src.cli import _validate_docx_file
    import argparse
    
    # Create a directory with .docx extension
    docx_dir = tmp_path / "document.docx"
    docx_dir.mkdir()
    
    with pytest.raises(argparse.ArgumentTypeError, match="is not a file"):
        _validate_docx_file(str(docx_dir))


def test_validate_docx_file_accepts_valid_docx(tmp_path: Path) -> None:
    """Test that _validate_docx_file accepts valid .docx files."""
    from src.cli import _validate_docx_file
    from docx import Document
    
    # Create a valid .docx file
    valid_docx = tmp_path / "valid.docx"
    doc = Document()
    doc.add_paragraph("Test content")
    doc.save(valid_docx)
    
    result = _validate_docx_file(str(valid_docx))
    assert result == valid_docx
    assert result.exists()
    assert result.suffix.lower() == ".docx"


def test_validate_docx_file_handles_case_insensitive_extension(tmp_path: Path) -> None:
    """Test that _validate_docx_file handles case-insensitive .docx extensions."""
    from src.cli import _validate_docx_file
    from docx import Document
    
    # Create files with different case extensions
    upper_docx = tmp_path / "document.DOCX"
    mixed_docx = tmp_path / "document.DoCx"
    
    doc = Document()
    doc.add_paragraph("Test")
    
    for docx_file in [upper_docx, mixed_docx]:
        doc.save(docx_file)
        result = _validate_docx_file(str(docx_file))
        assert result == docx_file


def test_validate_json_file_rejects_non_json_extensions(tmp_path: Path) -> None:
    """Test that _validate_json_file rejects files with non-.json extensions."""
    from src.cli import _validate_json_file
    import argparse
    
    # Create files with invalid extensions
    txt_file = tmp_path / "glossary.txt"
    txt_file.write_text('{"test": "value"}')
    
    yaml_file = tmp_path / "glossary.yaml"
    yaml_file.write_text("test: value")
    
    xml_file = tmp_path / "glossary.xml"
    xml_file.write_text("<root><test>value</test></root>")
    
    # Test various invalid extensions
    for invalid_file in [txt_file, yaml_file, xml_file]:
        with pytest.raises(argparse.ArgumentTypeError, match="must have .json extension"):
            _validate_json_file(str(invalid_file))


def test_validate_json_file_rejects_non_existent_files() -> None:
    """Test that _validate_json_file rejects non-existent files."""
    from src.cli import _validate_json_file
    import argparse
    
    with pytest.raises(argparse.ArgumentTypeError, match="does not exist"):
        _validate_json_file("/non/existent/glossary.json")


def test_validate_json_file_rejects_directories(tmp_path: Path) -> None:
    """Test that _validate_json_file rejects directories."""
    from src.cli import _validate_json_file
    import argparse
    
    # Create a directory with .json extension
    json_dir = tmp_path / "glossary.json"
    json_dir.mkdir()
    
    with pytest.raises(argparse.ArgumentTypeError, match="is not a file"):
        _validate_json_file(str(json_dir))


def test_validate_json_file_accepts_valid_json(tmp_path: Path) -> None:
    """Test that _validate_json_file accepts valid .json files."""
    from src.cli import _validate_json_file
    
    # Create a valid .json file
    valid_json = tmp_path / "glossary.json"
    valid_json.write_text('{"hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"}', encoding='utf-8')
    
    result = _validate_json_file(str(valid_json))
    assert result == valid_json
    assert result.exists()
    assert result.suffix.lower() == ".json"


def test_load_glossary_rejects_malformed_json(tmp_path: Path) -> None:
    """Test that load_glossary raises ValueError for malformed JSON."""
    from src.cli import load_glossary
    
    # Create file with malformed JSON
    malformed_json = tmp_path / "malformed.json"
    malformed_json.write_text('{"incomplete": json syntax')
    
    with pytest.raises(ValueError, match="is not valid JSON"):
        load_glossary(malformed_json)


def test_load_glossary_rejects_non_object_json(tmp_path: Path) -> None:
    """Test that load_glossary raises ValueError for non-object JSON."""
    from src.cli import load_glossary
    
    # Create file with JSON array instead of object
    array_json = tmp_path / "array.json"
    array_json.write_text('["not", "an", "object"]')
    
    with pytest.raises(ValueError, match="must contain a JSON object"):
        load_glossary(array_json)


def test_load_glossary_rejects_json_primitives(tmp_path: Path) -> None:
    """Test that load_glossary raises ValueError for JSON primitives."""
    from src.cli import load_glossary
    
    test_cases = [
        ('string.json', '"just a string"'),
        ('number.json', '42'),
        ('boolean.json', 'true'),
        ('null.json', 'null'),
    ]
    
    for filename, content in test_cases:
        invalid_json = tmp_path / filename
        invalid_json.write_text(content)
        
        with pytest.raises(ValueError, match="must contain a JSON object"):
            load_glossary(invalid_json)


def test_load_glossary_handles_mixed_data_types(tmp_path: Path) -> None:
    """Test that load_glossary converts all values to strings."""
    from src.cli import load_glossary
    
    # Create glossary with mixed data types
    mixed_json = tmp_path / "mixed.json"
    mixed_json.write_text(json.dumps({
        "string_key": "string_value",
        "number_key": 42,
        "boolean_key": True,
        "null_key": None,
        "nested_key": {"nested": "object"}
    }))
    
    result = load_glossary(mixed_json)
    
    # All values should be converted to strings
    assert result["string_key"] == "string_value"
    assert result["number_key"] == "42"
    assert result["boolean_key"] == "True"
    assert result["null_key"] == "None"
    assert result["nested_key"] == "{'nested': 'object'}"
    
    # All keys should also be strings
    for key in result.keys():
        assert isinstance(key, str)
    for value in result.values():
        assert isinstance(value, str)


def test_load_glossary_handles_unicode_content(tmp_path: Path) -> None:
    """Test that load_glossary handles Unicode content correctly."""
    from src.cli import load_glossary
    
    # Create glossary with Unicode content
    unicode_json = tmp_path / "unicode.json"
    unicode_content = {
        "Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ",
        "Good morning": "ਸੁਪਰਭਾਤ",
        "Thank you": "ਧੰਨਵਾਦ",
        "🙏": "ਨਮਸਕਾਰ"
    }
    unicode_json.write_text(json.dumps(unicode_content, ensure_ascii=False), encoding="utf-8")
    
    result = load_glossary(unicode_json)
    
    assert result["Hello"] == "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"
    assert result["Good morning"] == "ਸੁਪਰਭਾਤ"
    assert result["🙏"] == "ਨਮਸਕਾਰ"


def test_load_glossary_handles_empty_object(tmp_path: Path) -> None:
    """Test that load_glossary handles empty JSON object."""
    from src.cli import load_glossary
    
    empty_json = tmp_path / "empty.json"
    empty_json.write_text('{}')
    
    result = load_glossary(empty_json)
    assert result == {}
    assert isinstance(result, dict)


def test_main_handles_missing_input_file() -> None:
    """Test that main function handles missing input files gracefully."""
    from src.cli import main
    import argparse
    
    with pytest.raises(SystemExit):  # argparse raises SystemExit for invalid args
        main(["--input", "/non/existent/file.docx"])


def test_main_handles_invalid_log_level() -> None:
    """Test that main function handles invalid log levels."""
    from src.cli import main
    
    with pytest.raises(SystemExit):  # argparse raises SystemExit for invalid args
        main(["--input", "test.docx", "--log-level", "INVALID"])


def test_log_level_value_validation() -> None:
    """Test _log_level_value function validates log levels correctly."""
    from src.cli import _log_level_value
    import argparse
    
    # Valid log levels should pass
    valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    for level in valid_levels:
        result = _log_level_value(level)
        assert result == level
        
        # Test case insensitive
        result_lower = _log_level_value(level.lower())
        assert result_lower == level
    
    # Invalid log levels should raise error
    invalid_levels = ["INVALID", "VERBOSE", "123", ""]
    for level in invalid_levels:
        with pytest.raises(argparse.ArgumentTypeError, match="Invalid log level"):
            _log_level_value(level)