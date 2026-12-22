"""Structured representations of DOCX document elements for downstream processing."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument


class ElementKind(str, Enum):
    """Enumeration of supported document element categories."""

    PARAGRAPH = "paragraph"
    CODE_BLOCK = "code_block"
    TABLE = "table"
    TABLE_ROW = "table_row"
    TABLE_CELL = "table_cell"
    IMAGE = "image"


@dataclass
class InlineSpan:
    """Inline text segment with lightweight emphasis metadata."""

    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    style_name: Optional[str] = None
    start_index: Optional[int] = None
    end_index: Optional[int] = None


@dataclass
class NumberingInfo:
    """Numbering metadata for list-aware paragraph elements."""

    level: Optional[int] = None
    num_id: Optional[int] = None
    num_format: Optional[str] = None
    is_ordered: Optional[bool] = None


@dataclass
class TableGrid:
    """Tabular layout metadata describing the table grid."""

    row_count: int
    column_count: int
    column_widths: Tuple[Optional[int], ...] = ()
    has_merged_cells: bool = False


@dataclass
class ImageDescriptor:
    """Descriptor for embedded images or other drawing objects."""

    relationship_id: Optional[str] = None
    filename: Optional[str] = None
    content_type: Optional[str] = None
    width_px: Optional[int] = None
    height_px: Optional[int] = None


@dataclass
class DocumentElement:
    """Generic structured element extracted from a DOCX document."""

    kind: ElementKind
    location: Tuple[str, ...]
    text: str = ""
    style_name: Optional[str] = None
    spans: List[InlineSpan] = field(default_factory=list)
    numbering: Optional[NumberingInfo] = None
    is_heading: bool = False
    heading_level: Optional[int] = None
    alignment: Optional[str] = None
    language: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    children: List["DocumentElement"] = field(default_factory=list)


@dataclass
class ParagraphElement(DocumentElement):
    """Paragraph-level document element."""

    paragraph_index: Optional[int] = None
    section_index: Optional[int] = None
    in_header: bool = False
    in_footer: bool = False
    in_table: bool = False


@dataclass
class CodeBlockElement(ParagraphElement):
    """Preformatted/code paragraph element."""

    code_language: Optional[str] = None


@dataclass
class TableRowElement(DocumentElement):
    """Table row element containing child cells."""

    row_index: int = 0
    height: Optional[int] = None
    height_rule: Optional[str] = None
    section_index: Optional[int] = None
    in_header: bool = False
    in_footer: bool = False


@dataclass
class TableCellElement(DocumentElement):
    """Table cell element containing nested paragraphs or tables."""

    row_index: int = 0
    column_index: int = 0
    grid_span: int = 1
    vertical_merge: Optional[str] = None
    shading: Optional[str] = None
    width: Optional[int] = None
    section_index: Optional[int] = None
    in_header: bool = False
    in_footer: bool = False
    in_table: bool = True


@dataclass
class TableElement(DocumentElement):
    """Table element preserving grid layout data."""

    grid: TableGrid = field(default_factory=lambda: TableGrid(row_count=0, column_count=0))
    table_index: Optional[int] = None
    section_index: Optional[int] = None
    in_header: bool = False
    in_footer: bool = False


@dataclass
class ImageElement(DocumentElement):
    """Placeholder element describing an embedded image or drawing."""

    descriptor: ImageDescriptor = field(default_factory=ImageDescriptor)
    run_index: Optional[int] = None
    position_path: Tuple[str, ...] = field(default_factory=tuple)


@dataclass
class DocumentMetadata:
    """Aggregate metadata describing the DOCX document as a whole."""

    core_properties: Dict[str, Optional[str]] = field(default_factory=dict)
    section_count: int = 0
    paragraph_count: int = 0
    table_count: int = 0
    image_count: int = 0
    has_headers: bool = False
    has_footers: bool = False
    statistics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentLoadResult:
    """Container returned when a document is loaded alongside structured elements."""

    document: "DocxDocument"
    elements: List[DocumentElement]
    metadata: DocumentMetadata


__all__ = [
    "CodeBlockElement",
    "DocumentElement",
    "DocumentLoadResult",
    "DocumentMetadata",
    "ElementKind",
    "ImageDescriptor",
    "ImageElement",
    "InlineSpan",
    "NumberingInfo",
    "ParagraphElement",
    "TableCellElement",
    "TableElement",
    "TableGrid",
    "TableRowElement",
]