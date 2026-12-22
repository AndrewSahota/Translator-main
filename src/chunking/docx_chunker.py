"""Chunk extraction logic for python-docx documents leveraging structured elements."""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

from docx.document import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from src.io.document_elements import (
    CodeBlockElement,
    DocumentElement,
    DocumentLoadResult,
    DocumentMetadata,
    ElementKind,
    ImageElement,
    ParagraphElement,
    TableCellElement,
    TableElement,
    TableRowElement,
)
from src.io.docx_loader import DocxLoader
from src.models.chunk import Chunk, ChunkManifest, ChunkType
from src.utils.logging import get_logger

TRACE_LEVEL = 5
if logging.getLevelName(TRACE_LEVEL) != "TRACE":
    logging.addLevelName(TRACE_LEVEL, "TRACE")

LOGGER = get_logger(__name__)


@dataclass(frozen=True)
class ChunkingResult:
    """Container bundling chunks, their manifest, and optional document metadata."""

    chunks: List[Chunk]
    manifest: ChunkManifest
    document_metadata: Optional[DocumentMetadata] = None


@dataclass(frozen=True)
class ChunkTarget:
    """Streaming container pairing a chunk with its target paragraph."""

    ordinal: int
    chunk: Chunk
    paragraph: Paragraph


class _ChunkManifestBuilder:
    """Helper accumulating chunks and their relationships prior to manifest creation."""

    def __init__(self) -> None:
        self.chunks: List[Chunk] = []
        self.parents: Dict[str, Optional[str]] = {}
        self.children: Dict[str, List[str]] = {}

    def append(self, chunk: Chunk, parent_id: Optional[str]) -> None:
        self.chunks.append(chunk)
        self.parents[chunk.chunk_id] = parent_id
        self.children.setdefault(chunk.chunk_id, [])
        if parent_id is not None:
            self.children.setdefault(parent_id, []).append(chunk.chunk_id)


class _ParagraphLocator:
    """Builds a mapping from structured location paths to python-docx Paragraph objects."""

    def __init__(self, document: DocxDocument) -> None:
        self._document = document

    def build(self) -> Dict[str, Paragraph]:
        mapping: Dict[str, Paragraph] = {}
        self._collect_body(mapping)
        for section_index, section in enumerate(self._document.sections):
            header_path = [f"section[{section_index}]", "header"]
            self._collect_container(section.header, header_path, mapping)
            footer_path = [f"section[{section_index}]", "footer"]
            self._collect_container(section.footer, footer_path, mapping)
        return mapping

    def _collect_body(self, mapping: Dict[str, Paragraph]) -> None:
        paragraph_index = 0
        table_index = 0
        for block in DocxChunker._iter_block_items(self._document):
            if isinstance(block, Paragraph):
                location = ".".join(["body", f"paragraph[{paragraph_index}]"])
                mapping[location] = block
                paragraph_index += 1
            elif isinstance(block, Table):
                table_path = ["body", f"table[{table_index}]"]
                self._collect_table(block, table_path, mapping)
                table_index += 1

    def _collect_container(
        self, container: Any, base_path: List[str], mapping: Dict[str, Paragraph]
    ) -> None:
        paragraph_index = 0
        table_index = 0
        for block in DocxChunker._iter_block_items(container):
            if isinstance(block, Paragraph):
                location = ".".join(base_path + [f"paragraph[{paragraph_index}]"])
                mapping[location] = block
                paragraph_index += 1
            elif isinstance(block, Table):
                table_path = base_path + [f"table[{table_index}]"]
                self._collect_table(block, table_path, mapping)
                table_index += 1

    def _collect_table(
        self, table: Table, base_path: List[str], mapping: Dict[str, Paragraph]
    ) -> None:
        for row_index, row in enumerate(table.rows):
            row_path = base_path + [f"row[{row_index}]"]
            for column_index, cell in enumerate(row.cells):
                cell_path = row_path + [f"cell[{column_index}]"]
                paragraph_index = 0
                nested_table_index = 0
                for block in DocxChunker._iter_block_items(cell):
                    if isinstance(block, Paragraph):
                        location = ".".join(cell_path + [f"paragraph[{paragraph_index}]"])
                        mapping[location] = block
                        paragraph_index += 1
                    elif isinstance(block, Table):
                        nested_path = cell_path + [f"table[{nested_table_index}]"]
                        self._collect_table(block, nested_path, mapping)
                        nested_table_index += 1


class DocxChunker:
    """Extracts logical text chunks from python-docx documents using structured elements."""

    MAX_PARAGRAPH_CHARS = 3000
    _SENTENCE_BOUNDARY = re.compile(r"[.!?](?:[\"')\]]?)\s+", re.MULTILINE)
    _REWRITABLE_TYPES = {
        ChunkType.PARAGRAPH,
        ChunkType.LIST_ITEM,
        ChunkType.HEADER,
        ChunkType.FOOTER,
        ChunkType.CODE,
        ChunkType.TABLE_CELL,
    }

    def __init__(self, loader: Optional[DocxLoader] = None) -> None:
        self._loader = loader or DocxLoader()
        self._last_chunk_type: Optional[ChunkType] = None

    def extract_chunks(
        self, document_or_result: Union[DocxDocument, DocumentLoadResult]
    ) -> List[Chunk]:
        """Return all chunks from the document or structured load result."""
        return self.chunk_document(document_or_result).chunks

    def iter_document_chunks(
        self, document_or_result: Union[DocxDocument, DocumentLoadResult]
    ) -> Iterator[Chunk]:
        """Yield chunks extracted from the supplied document without paragraph references."""
        yield from self.extract_chunks(document_or_result)

    def chunk_with_manifest(
        self, document_or_result: Union[DocxDocument, DocumentLoadResult]
    ) -> Tuple[List[Chunk], ChunkManifest]:
        """Return chunks and their manifest as a tuple."""
        result = self.chunk_document(document_or_result)
        return result.chunks, result.manifest

    def chunk_document(
        self, document_or_result: Union[DocxDocument, DocumentLoadResult]
    ) -> ChunkingResult:
        """Produce chunks, their manifest, and document metadata."""
        try:
            load_result = self._ensure_load_result(document_or_result)
            if load_result.elements is None:
                LOGGER.warning("Load result has no elements, returning empty chunking result")
                empty_manifest = ChunkManifest(chunks=[], parents={}, children={})
                return ChunkingResult(chunks=[], manifest=empty_manifest, document_metadata=load_result.metadata)
                
            builder = _ChunkManifestBuilder()
            location_index: Dict[str, str] = {}
            self._last_chunk_type = None

            for element in load_result.elements:
                try:
                    self._process_element(
                        element=element,
                        builder=builder,
                        location_index=location_index,
                        inherited_parent_id=None,
                    )
                except Exception as e:
                    LOGGER.error("Error processing element %s: %s", getattr(element, "location", "unknown"), e)
                    # Continue processing other elements even if one fails

            manifest = ChunkManifest(
                chunks=builder.chunks,
                parents=builder.parents,
                children=builder.children,
            )
            return ChunkingResult(
                chunks=builder.chunks,
                manifest=manifest,
                document_metadata=load_result.metadata,
            )
        except Exception as e:
            import traceback
            LOGGER.error("Critical error in chunk_document: %s", e)
            LOGGER.error("Traceback: %s", traceback.format_exc())
            # Return a minimal result to avoid complete failure
            empty_manifest = ChunkManifest(chunks=[], parents={}, children={})
            return ChunkingResult(chunks=[], manifest=empty_manifest, document_metadata=None)

    def stream_chunk_targets(
        self,
        document: DocxDocument,
        *,
        include_non_translatable: bool = False,
    ) -> Iterator[ChunkTarget]:
        """Yield chunk targets in document order for streaming translation workflows."""
        try:
            result = self.chunk_document(document)
            paragraph_map = _ParagraphLocator(document).build()
        except Exception as e:
            LOGGER.error("Failed to chunk document or build paragraph map: %s", e)
            return

        for ordinal, chunk in enumerate(result.chunks):
            if not include_non_translatable and not self._should_emit_paragraph_target(chunk):
                continue
            
            # Add null check for chunk.metadata
            if chunk.metadata is None:
                LOGGER.warning("Chunk %s has None metadata, skipping", chunk.chunk_id)
                continue
                
            source_location = chunk.metadata.get("source_location")
            # Explicit null and type checking for source_location
            if source_location is None:
                LOGGER.debug("Chunk %s has no source_location metadata", chunk.chunk_id)
                continue
            if not isinstance(source_location, str) or not source_location.strip():
                LOGGER.warning("Chunk %s has invalid source_location: %r", chunk.chunk_id, source_location)
                continue
                
            paragraph = paragraph_map.get(source_location)
            if paragraph is None:
                LOGGER.debug("No paragraph found for source_location: %s", source_location)
                continue
            yield ChunkTarget(ordinal=ordinal, chunk=chunk, paragraph=paragraph)

    def iter_chunk_targets(
        self, document: DocxDocument
    ) -> Iterator[Tuple[Chunk, Paragraph]]:
        """Yield chunk/paragraph pairs for translation rewriting purposes."""
        for target in self.stream_chunk_targets(document):
            yield target.chunk, target.paragraph

    def _process_element(
        self,
        element: DocumentElement,
        builder: _ChunkManifestBuilder,
        location_index: Dict[str, str],
        inherited_parent_id: Optional[str],
    ) -> None:
        parent_id = self._resolve_parent_id(element, location_index, inherited_parent_id)
        location_str = self._join_location(element.location)

        if isinstance(element, TableElement):
            chunk = self._build_table_chunk(element)
            builder.append(chunk, parent_id)
            self._log_chunk_type_change(chunk.chunk_type, chunk.chunk_id)
            location_index[location_str] = chunk.chunk_id
            parent_for_children = chunk.chunk_id

        elif isinstance(element, TableCellElement):
            chunk = self._build_table_cell_chunk(element)
            builder.append(chunk, parent_id)
            self._log_chunk_type_change(chunk.chunk_type, chunk.chunk_id)
            location_index[location_str] = chunk.chunk_id
            parent_for_children = chunk.chunk_id

        elif isinstance(element, ParagraphElement):
            chunk_pairs = self._build_paragraph_chunks(element, parent_id)
            parent_for_children = parent_id
            if chunk_pairs:
                location_index[location_str] = chunk_pairs[0][0].chunk_id
                parent_for_children = chunk_pairs[0][0].chunk_id
            for chunk, declared_parent in chunk_pairs:
                builder.append(chunk, declared_parent)
                self._log_chunk_type_change(chunk.chunk_type, chunk.chunk_id)
                if "split[" in chunk.chunk_id:
                    location_index[self._join_location(chunk.location_path)] = chunk.chunk_id

        elif isinstance(element, ImageElement):
            chunk = self._build_image_chunk(element)
            builder.append(chunk, parent_id)
            self._log_chunk_type_change(chunk.chunk_type, chunk.chunk_id)
            location_index[location_str] = chunk.chunk_id
            parent_for_children = chunk.chunk_id

        else:
            parent_for_children = parent_id

        for child in element.children:
            self._process_element(
                child,
                builder=builder,
                location_index=location_index,
                inherited_parent_id=parent_for_children,
            )

    def _build_paragraph_chunks(
        self, element: ParagraphElement, inherited_parent_id: Optional[str]
    ) -> List[Tuple[Chunk, Optional[str]]]:
        base_metadata = self._paragraph_metadata(element)
        base_location = tuple(element.location)
        base_id = ".".join(base_location)
        text = element.text or ""
        parts, strategy = self._split_paragraph_text(text)

        if len(parts) == 1:
            metadata = dict(base_metadata)
            metadata.update(
                {
                    "translatable": True,
                    "source_location": base_id,
                }
            )
            chunk = Chunk(
                id=base_id,
                text=parts[0],
                chunk_type=self._resolve_paragraph_chunk_type(element),
                location_path=base_location,
                style_name=element.style_name,
                metadata=metadata,
                hierarchy_path=base_location,
            )
            return [(chunk, inherited_parent_id)]

        LOGGER.log(
            TRACE_LEVEL, "Split paragraph %s into %d sub-chunks", base_id, len(parts)
        )
        parent_metadata = dict(base_metadata)
        parent_metadata.update(
            {
                "translatable": False,
                "source_location": base_id,
                "split": {"count": len(parts), "strategy": strategy, "role": "parent"},
            }
        )
        parent_chunk = Chunk(
            id=base_id,
            text="",
            chunk_type=ChunkType.METADATA,
            location_path=base_location,
            style_name=element.style_name,
            metadata=parent_metadata,
            hierarchy_path=base_location,
        )
        chunks: List[Tuple[Chunk, Optional[str]]] = [(parent_chunk, inherited_parent_id)]

        for index, part in enumerate(parts):
            split_location = base_location + (f"split[{index}]",)
            split_metadata = dict(base_metadata)
            split_metadata.update(
                {
                    "translatable": True,
                    "source_location": base_id,
                    "split": {
                        "count": len(parts),
                        "index": index,
                        "strategy": strategy,
                        "parent_id": parent_chunk.chunk_id,
                    },
                }
            )
            chunk = Chunk(
                id=".".join(split_location),
                text=part,
                chunk_type=self._resolve_paragraph_chunk_type(element),
                location_path=split_location,
                style_name=element.style_name,
                metadata=split_metadata,
                hierarchy_path=split_location,
            )
            chunks.append((chunk, parent_chunk.chunk_id))
        return chunks

    def _build_table_chunk(self, element: TableElement) -> Chunk:
        base_location = tuple(element.location)
        base_id = ".".join(base_location)
        rows = self._collect_table_rows(element)
        markdown = self._render_table_markdown(rows)
        metadata = self._table_metadata(element)
        metadata.update(
            {
                "translatable": True,
                "source_location": base_id,
                "render_format": "gfm_table",
            }
        )
        return Chunk(
            id=base_id,
            text=markdown,
            chunk_type=ChunkType.TABLE,
            location_path=base_location,
            style_name=element.style_name,
            metadata=metadata,
            hierarchy_path=base_location,
        )

    def _build_table_cell_chunk(self, element: TableCellElement) -> Chunk:
        base_location = tuple(element.location)
        base_id = ".".join(base_location)
        
        # Add minimal null checks for children
        children = getattr(element, 'children', None) or []
        paragraph_texts = [
            child.text or ""
            for child in children
            if isinstance(child, ParagraphElement)
        ]
        text = element.text or "\n".join(filter(None, paragraph_texts)) or ""
        
        # Add null check for metadata but preserve original behavior
        metadata = dict(element.metadata) if element.metadata is not None else {}
        metadata.update(
            {
                "element_kind": element.kind.value,
                "row_index": element.row_index,
                "column_index": element.column_index,
                "grid_span": element.grid_span,
                "vertical_merge": element.vertical_merge,
                "role": "table_cell",
                "translatable": False,
                "source_location": base_id,
            }
        )
        paragraph_locations = [
            ".".join(child.location)
            for child in children
            if isinstance(child, ParagraphElement)
        ]
        if paragraph_locations:
            metadata["paragraph_locations"] = tuple(paragraph_locations)
        nested_tables = [
            ".".join(child.location)
            for child in children
            if isinstance(child, TableElement)
        ]
        if nested_tables:
            metadata["nested_tables"] = tuple(nested_tables)
        return Chunk(
            id=base_id,
            text=text,
            chunk_type=ChunkType.METADATA,
            location_path=base_location,
            style_name=element.style_name,
            metadata=metadata,
            hierarchy_path=base_location,
        )

    def _build_image_chunk(self, element: ImageElement) -> Chunk:
        base_location = tuple(element.location) if element.location else tuple()
        base_id = ".".join(base_location) if base_location else "unknown_image"
        
        # Add null check for element.metadata
        metadata = dict(element.metadata) if element.metadata is not None else {}
        
        try:
            descriptor_dict = {}
            if hasattr(element, "descriptor") and element.descriptor is not None:
                try:
                    descriptor_dict = asdict(element.descriptor)
                except Exception as e:
                    LOGGER.warning("Error converting image descriptor to dict: %s", e)
                    descriptor_dict = {"error": str(e)}
                    
            metadata.update(
                {
                    "element_kind": element.kind.value if element.kind else "image",
                    "descriptor": descriptor_dict,
                    "translatable": False,
                    "skip_reason": "non_text_element",
                    "source_location": base_id,
                }
            )
        except Exception as e:
            LOGGER.warning("Error updating image metadata: %s", e)
            metadata.update(
                {
                    "element_kind": "image",
                    "translatable": False,
                    "skip_reason": "non_text_element",
                    "source_location": base_id,
                }
            )
            
        return Chunk(
            id=base_id,
            text="",
            chunk_type=ChunkType.IMAGE,
            location_path=base_location,
            style_name=getattr(element, "style_name", ""),
            metadata=metadata,
            hierarchy_path=base_location,
        )

    def _paragraph_metadata(self, element: ParagraphElement) -> Dict[str, Any]:
        # Add null check for element.metadata
        metadata = dict(element.metadata) if element.metadata is not None else {}
        
        # Safely access element attributes with null checks
        try:
            metadata.update(
                {
                    "element_kind": element.kind.value if element.kind else "unknown",
                    "is_heading": getattr(element, "is_heading", False),
                    "heading_level": getattr(element, "heading_level", None),
                    "alignment": getattr(element, "alignment", None),
                    "language": getattr(element, "language", None),
                    "style_name": getattr(element, "style_name", None),
                    "in_header": getattr(element, "in_header", False),
                    "in_footer": getattr(element, "in_footer", False),
                    "in_table": getattr(element, "in_table", False),
                }
            )
        except Exception as e:
            LOGGER.warning("Error accessing element attributes: %s", e)
            
        numbering = getattr(element, "numbering", None)
        if numbering is not None:
            try:
                metadata["numbering"] = {
                    "level": getattr(numbering, "level", None),
                    "num_id": getattr(numbering, "num_id", None),
                    "num_format": getattr(numbering, "num_format", None),
                    "is_ordered": getattr(numbering, "is_ordered", False),
                }
            except Exception as e:
                LOGGER.warning("Error accessing numbering attributes: %s", e)
                
        if isinstance(element, CodeBlockElement):
            try:
                metadata["code_language"] = getattr(element, "code_language", None)
            except Exception as e:
                LOGGER.warning("Error accessing code_language: %s", e)
        return metadata

    def _table_metadata(self, element: TableElement) -> Dict[str, Any]:
        # Add null check for element.metadata
        metadata = dict(element.metadata) if element.metadata is not None else {}
        
        try:
            metadata["element_kind"] = element.kind.value if element.kind else "table"
            
            # Add null checks for grid properties
            if hasattr(element, "grid") and element.grid is not None:
                metadata["grid"] = {
                    "row_count": getattr(element.grid, "row_count", 0),
                    "column_count": getattr(element.grid, "column_count", 0),
                    "column_widths": list(getattr(element.grid, "column_widths", [])),
                    "has_merged_cells": getattr(element.grid, "has_merged_cells", False),
                }
            else:
                metadata["grid"] = {"row_count": 0, "column_count": 0, "column_widths": [], "has_merged_cells": False}
                
        except Exception as e:
            LOGGER.warning("Error accessing table element properties: %s", e)
            metadata["element_kind"] = "table"
            metadata["grid"] = {"row_count": 0, "column_count": 0, "column_widths": [], "has_merged_cells": False}
            
        metadata["cells"] = []
        try:
            for row_element in (element.children or []):
                if not isinstance(row_element, TableRowElement):
                    continue
                row_entry: Dict[str, Any] = {
                    "location": ".".join(row_element.location) if row_element.location else "",
                    "row_index": getattr(row_element, "row_index", 0),
                    "metadata": dict(row_element.metadata) if row_element.metadata is not None else {},
                    "cells": [],
                }
                for cell_element in (row_element.children or []):
                    if not isinstance(cell_element, TableCellElement):
                        continue
                    cell_entry: Dict[str, Any] = {
                        "location": ".".join(cell_element.location) if cell_element.location else "",
                        "row_index": getattr(cell_element, "row_index", 0),
                        "column_index": getattr(cell_element, "column_index", 0),
                        "grid_span": getattr(cell_element, "grid_span", 1),
                        "vertical_merge": getattr(cell_element, "vertical_merge", None),
                        "metadata": dict(cell_element.metadata) if cell_element.metadata is not None else {},
                        "text": getattr(cell_element, "text", ""),
                    }
                    paragraphs: List[Dict[str, Any]] = []
                    for child in (cell_element.children or []):
                        if isinstance(child, ParagraphElement):
                            paragraphs.append(
                                {
                                    "location": ".".join(child.location) if child.location else "",
                                    "text": getattr(child, "text", ""),
                                    "style_name": getattr(child, "style_name", ""),
                                }
                            )
                    if paragraphs:
                        cell_entry["paragraphs"] = paragraphs
                    row_entry["cells"].append(cell_entry)
                metadata["cells"].append(row_entry)
        except Exception as e:
            LOGGER.warning("Error processing table cells: %s", e)
        return metadata

    def _collect_table_rows(self, element: TableElement) -> List[List[str]]:
        rows: List[List[str]] = []
        for row_element in element.children:
            if not isinstance(row_element, TableRowElement):
                continue
            row_cells: List[str] = []
            for cell_element in row_element.children:
                if not isinstance(cell_element, TableCellElement):
                    continue
                cell_text = cell_element.text or ""
                if not cell_text:
                    paragraphs = [
                        child.text
                        for child in cell_element.children
                        if isinstance(child, ParagraphElement)
                    ]
                    cell_text = "\n".join(paragraphs)
                row_cells.append(cell_text)
            rows.append(row_cells)
        max_columns = max((len(row) for row in rows), default=0)
        for row in rows:
            if len(row) < max_columns:
                row.extend([""] * (max_columns - len(row)))
        return rows

    def _render_table_markdown(self, rows: List[List[str]]) -> str:
        if not rows:
            return ""
        normalized_rows: List[List[str]] = [
            [self._normalize_table_cell_text(cell) for cell in row] for row in rows
        ]
        column_count = len(normalized_rows[0])
        column_widths = [0] * column_count
        for row in normalized_rows:
            for index, cell in enumerate(row):
                column_widths[index] = max(column_widths[index], len(cell))
        column_widths = [max(width, 3) for width in column_widths]

        def format_row(row: List[str]) -> str:
            padded = [
                cell + " " * (column_widths[idx] - len(cell))
                for idx, cell in enumerate(row)
            ]
            return "| " + " | ".join(padded) + " |"

        header = format_row(normalized_rows[0])
        separator_cells = ["-" * column_widths[idx] for idx in range(column_count)]
        separator = "| " + " | ".join(separator_cells) + " |"
        body = [format_row(row) for row in normalized_rows[1:]]
        return "\n".join([header, separator, *body])

    @staticmethod
    def _normalize_table_cell_text(cell: str) -> str:
        return (
            cell.replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\n", "<br />")
            .strip()
        )

    def _split_paragraph_text(self, text: str) -> Tuple[List[str], str]:
        if not text:
            return [text], "none"
        if len(text) <= self.MAX_PARAGRAPH_CHARS:
            return [text], "none"
        boundaries = [match.end() for match in self._SENTENCE_BOUNDARY.finditer(text)]
        if not boundaries:
            return self._chunk_by_size(text, self.MAX_PARAGRAPH_CHARS), "hard"

        parts: List[str] = []
        last_index = 0
        boundary_index = 0
        text_length = len(text)

        while boundary_index < len(boundaries):
            boundary = boundaries[boundary_index]
            if boundary - last_index <= self.MAX_PARAGRAPH_CHARS:
                next_boundary = (
                    boundaries[boundary_index + 1]
                    if boundary_index + 1 < len(boundaries)
                    else None
                )
                if next_boundary is None or next_boundary - last_index > self.MAX_PARAGRAPH_CHARS:
                    if boundary > last_index:
                        parts.append(text[last_index:boundary])
                        last_index = boundary
                boundary_index += 1
            else:
                fallback_end = min(last_index + self.MAX_PARAGRAPH_CHARS, text_length)
                if fallback_end > last_index:
                    parts.append(text[last_index:fallback_end])
                last_index = fallback_end
                while boundary_index < len(boundaries) and boundaries[boundary_index] <= last_index:
                    boundary_index += 1

        if last_index < text_length:
            parts.append(text[last_index:])

        if any(len(part) > self.MAX_PARAGRAPH_CHARS for part in parts):
            return self._chunk_by_size(text, self.MAX_PARAGRAPH_CHARS), "hard"
        return parts, "sentence"

    @staticmethod
    def _chunk_by_size(text: str, max_chars: int) -> List[str]:
        return [text[index : index + max_chars] for index in range(0, len(text), max_chars)]

    def _resolve_paragraph_chunk_type(self, element: ParagraphElement) -> ChunkType:
        if isinstance(element, CodeBlockElement):
            return ChunkType.CODE
        if element.in_header:
            return ChunkType.HEADER
        if element.in_footer:
            return ChunkType.FOOTER
        if element.numbering and element.numbering.level is not None:
            return ChunkType.LIST_ITEM
        if element.in_table:
            return ChunkType.TABLE_CELL
        return ChunkType.PARAGRAPH

    def _resolve_parent_id(
        self,
        element: DocumentElement,
        location_index: Dict[str, str],
        inherited_parent_id: Optional[str],
    ) -> Optional[str]:
        # Add null check for element.metadata
        if element.metadata is None:
            LOGGER.debug("Element has None metadata, using inherited parent_id")
            return inherited_parent_id
            
        parent_path = element.metadata.get("parent_path")
        if isinstance(parent_path, str) and parent_path.strip():
            resolved = location_index.get(parent_path)
            if resolved is not None:
                return resolved
        return inherited_parent_id

    def _log_chunk_type_change(self, new_type: ChunkType, chunk_id: str) -> None:
        if self._last_chunk_type is None:
            self._last_chunk_type = new_type
            return
        if new_type != self._last_chunk_type:
            LOGGER.log(
                TRACE_LEVEL,
                "Chunk type changed %s -> %s at %s",
                self._last_chunk_type.value,
                new_type.value,
                chunk_id,
            )
        self._last_chunk_type = new_type

    def _should_emit_paragraph_target(self, chunk: Chunk) -> bool:
        if chunk.chunk_type not in self._REWRITABLE_TYPES:
            return False
            
        # Add null check for chunk.metadata
        if chunk.metadata is None:
            LOGGER.warning("Chunk %s has None metadata, treating as non-translatable", chunk.chunk_id)
            return False
            
        split_meta = chunk.metadata.get("split")
        if isinstance(split_meta, dict) and split_meta.get("index") is not None:
            return False
        if not chunk.metadata.get("translatable", True):
            return False
        return True

    @staticmethod
    def _join_location(location: Sequence[str]) -> str:
        return ".".join(str(token) for token in location)

    @staticmethod
    def _ensure_load_result(
        document_or_result: Union[DocxDocument, DocumentLoadResult]
    ) -> DocumentLoadResult:
        if isinstance(document_or_result, DocumentLoadResult):
            return document_or_result
        if isinstance(document_or_result, DocxDocument):
            elements, metadata = DocxLoader.collect_elements(document_or_result)
            return DocumentLoadResult(
                document=document_or_result,
                elements=elements,
                metadata=metadata,
            )
        raise TypeError(
            f"Unsupported input type {type(document_or_result)!r} for chunking."
        )

    @staticmethod
    def _iter_block_items(container: Any) -> Iterator[Union[Paragraph, Table]]:
        if isinstance(container, DocxDocument):
            parent_element = container.element.body
        elif isinstance(container, _Cell):
            parent_element = container._tc
        elif hasattr(container, "element"):
            parent_element = container.element
        elif hasattr(container, "_element"):
            parent_element = container._element
        else:
            raise AttributeError(f"Unsupported container type: {type(container)!r}")

        for child in parent_element.iterchildren():
            if isinstance(child, CT_P):
                yield Paragraph(child, container)
            elif isinstance(child, CT_Tbl):
                yield Table(child, container)