"""Utilities for loading and creating DOCX documents."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union
from typing import Literal, overload, TYPE_CHECKING

if TYPE_CHECKING:
    from src.io.streaming_docx_loader import StreamingDocxLoader
    from src.io.robust_docx_loader import RobustDocxLoader

from docx import Document
from docx.document import Document as DocxDocument
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from src.config.settings import TranslationSettings
from src.io.document_elements import (
    CodeBlockElement,
    DocumentElement,
    DocumentLoadResult,
    DocumentMetadata,
    ElementKind,
    ImageDescriptor,
    ImageElement,
    InlineSpan,
    NumberingInfo,
    ParagraphElement,
    TableCellElement,
    TableElement,
    TableGrid,
    TableRowElement,
)
from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class DocxLoader:
    """Provides helper methods for working with python-docx documents."""

    def __init__(self, settings: Optional[TranslationSettings] = None):
        """Initialize DocxLoader with optional settings for streaming support."""
        self.settings = settings or TranslationSettings()
        self._streaming_loader: Optional["StreamingDocxLoader"] = None
        self._robust_loader: Optional["RobustDocxLoader"] = None
        
    @property
    def streaming_loader(self) -> "StreamingDocxLoader":
        """Lazy-initialize streaming loader when needed."""
        if self._streaming_loader is None:
            from src.io.streaming_docx_loader import StreamingDocxLoader
            self._streaming_loader = StreamingDocxLoader(self.settings)
        return self._streaming_loader
    
    @property
    def robust_loader(self) -> "RobustDocxLoader":
        """Lazy-initialize robust loader when needed."""
        if self._robust_loader is None:
            from src.io.robust_docx_loader import RobustDocxLoader
            self._robust_loader = RobustDocxLoader(self.settings)
        return self._robust_loader

    @overload
    def load_document(self, path: Path, *, include_elements: Literal[True]) -> DocumentLoadResult:
        ...

    @overload
    def load_document(self, path: Path, *, include_elements: Literal[False] = False) -> DocxDocument:
        ...

    @overload
    def load_document(self, path: Path, *, include_elements: bool) -> DocxDocument | DocumentLoadResult:
        ...

    def load_document(self, path: Path, *, include_elements: bool = False) -> DocxDocument | DocumentLoadResult:
        """Load a DOCX document from the provided filesystem path.

        Uses streaming approach for large files to prevent OOM crashes, while maintaining
        backward compatibility for smaller files.

        Args:
            path: Filesystem location of the DOCX file to load.
            include_elements: When true, return the structured representation alongside the document.

        Returns:
            DocxDocument: The raw python-docx document when ``include_elements`` is false (default).
            DocumentLoadResult: A container with the raw document, structured elements, and aggregate
                metadata when ``include_elements`` is true.

        Raises:
            FileNotFoundError: If ``path`` does not resolve to an existing DOCX file.
        """
        resolved_path = Path(path)
        if not resolved_path.exists():
            raise FileNotFoundError(f"Document not found at {resolved_path}")

        # Check if streaming should be used first for large documents
        use_streaming = self.streaming_loader.should_use_streaming(resolved_path)
        
        if use_streaming and include_elements:
            LOGGER.info(f"Using streaming loader for large document: {resolved_path}")
            try:
                return self.streaming_loader.load_document_streaming(
                    resolved_path,
                    include_elements=include_elements
                )
            except Exception as e:
                LOGGER.warning(f"Streaming failed, falling back to robust/regular loading: {e}")
                # Fall through to robust parsing or regular loading

        # Check if robust parsing should be used
        use_robust_parsing = (self.settings.enable_robust_parsing and include_elements)
        
        if use_robust_parsing:
            LOGGER.info(f"Using robust parsing for document: {resolved_path}")
            try:
                return self.robust_loader.load_document_robust(
                    resolved_path,
                    include_elements=include_elements
                )
            except Exception as e:
                if self.settings.fallback_on_error:
                    LOGGER.warning(f"Robust parsing failed, falling back to regular loading: {e}")
                    # Fall through to regular loading
                else:
                    raise

        # Regular loading for small files or when streaming fails
        LOGGER.debug("Loading DOCX document from %s", resolved_path)
        document = Document(str(resolved_path))

        if include_elements:
            elements, metadata = self.collect_elements(document)
            metadata.statistics["source_path"] = str(resolved_path)
            return DocumentLoadResult(document=document, elements=elements, metadata=metadata)
        return document

    # Static methods for backward compatibility
    @staticmethod
    @overload
    def load_document_static(path: Path, *, include_elements: Literal[True]) -> DocumentLoadResult:
        ...

    @staticmethod
    @overload
    def load_document_static(path: Path, *, include_elements: Literal[False] = False) -> DocxDocument:
        ...

    @staticmethod
    @overload
    def load_document_static(path: Path, *, include_elements: bool) -> DocxDocument | DocumentLoadResult:
        ...

    @staticmethod
    def load_document_static(path: Path, *, include_elements: bool = False) -> DocxDocument | DocumentLoadResult:
        """Static version of load_document for backward compatibility."""
        loader = DocxLoader()
        return loader.load_document(path, include_elements=include_elements)

    @staticmethod
    def create_document() -> DocxDocument:
        """Create a new in-memory DOCX document."""
        LOGGER.debug("Creating new in-memory DOCX document")
        return Document()

    def collect_elements(self, document: DocxDocument) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Materialize structured document elements and aggregate metadata from a DOCX document."""
        builder = _DocumentElementBuilder(document)
        elements = builder.build()
        metadata = builder.build_metadata()
        return elements, metadata

    @staticmethod
    def collect_elements_static(document: DocxDocument) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Static version of collect_elements for backward compatibility."""
        builder = _DocumentElementBuilder(document)
        elements = builder.build()
        metadata = builder.build_metadata()
        return elements, metadata


class _DocumentElementBuilder:
    """Traverses a DOCX document and produces structured DocumentElement instances."""

    def __init__(self, document: DocxDocument) -> None:
        self._document = document
        self._elements: List[DocumentElement] = []
        self._paragraph_count = 0
        self._table_count = 0
        self._image_count = 0
        self._word_count = 0
        self._character_count = 0

    def build(self) -> List[DocumentElement]:
        LOGGER.debug("Extracting structured elements from DOCX document")
        self._elements.extend(self._traverse_body())

        for section_index, section in enumerate(self._document.sections):
            header_path = [f"section[{section_index}]", "header"]
            self._elements.extend(
                self._traverse_container(
                    section.header,
                    header_path,
                    section_index=section_index,
                    in_header=True,
                    in_footer=False,
                )
            )
            footer_path = [f"section[{section_index}]", "footer"]
            self._elements.extend(
                self._traverse_container(
                    section.footer,
                    footer_path,
                    section_index=section_index,
                    in_header=False,
                    in_footer=True,
                )
            )

        return self._elements

    def build_metadata(self) -> DocumentMetadata:
        statistics = {
            "element_count": self._count_elements_recursive(self._elements),
            "word_count": self._word_count,
            "character_count": self._character_count,
        }

        metadata = DocumentMetadata(
            core_properties=self._extract_core_properties(),
            section_count=len(self._document.sections),
            paragraph_count=self._paragraph_count,
            table_count=self._table_count,
            image_count=self._image_count,
            has_headers=self._has_populated_header(),
            has_footers=self._has_populated_footer(),
            statistics=statistics,
        )
        return metadata

    def _traverse_body(self) -> Iterator[DocumentElement]:
        paragraph_index = 0
        table_index = 0
        for block in self._iter_block_items(self._document):
            if isinstance(block, Paragraph):
                location = ["body", f"paragraph[{paragraph_index}]"]
                yield self._build_paragraph_element(
                    block,
                    location_path=location,
                    section_index=None,
                    in_header=False,
                    in_footer=False,
                    in_table=False,
                )
                paragraph_index += 1
            elif isinstance(block, Table):
                location = ["body", f"table[{table_index}]"]
                yield self._build_table_element(
                    block,
                    location_path=location,
                    section_index=None,
                    in_header=False,
                    in_footer=False,
                )
                table_index += 1

    def _traverse_container(
        self,
        container: Any,
        base_path: List[str],
        *,
        section_index: Optional[int],
        in_header: bool,
        in_footer: bool,
    ) -> Iterator[DocumentElement]:
        paragraph_index = 0
        table_index = 0
        for block in self._iter_block_items(container):
            if isinstance(block, Paragraph):
                location = base_path + [f"paragraph[{paragraph_index}]"]
                yield self._build_paragraph_element(
                    block,
                    location_path=location,
                    section_index=section_index,
                    in_header=in_header,
                    in_footer=in_footer,
                    in_table=False,
                )
                paragraph_index += 1
            elif isinstance(block, Table):
                location = base_path + [f"table[{table_index}]"]
                yield self._build_table_element(
                    block,
                    location_path=location,
                    section_index=section_index,
                    in_header=in_header,
                    in_footer=in_footer,
                )
                table_index += 1

    def _build_paragraph_element(
        self,
        paragraph: Paragraph,
        *,
        location_path: List[str],
        section_index: Optional[int],
        in_header: bool,
        in_footer: bool,
        in_table: bool,
    ) -> DocumentElement:
        style_name = self._safe_style_name(paragraph.style)
        paragraph_kind = self._resolve_paragraph_kind(paragraph, style_name)
        is_heading = self._is_heading(paragraph, style_name)
        heading_level = self._extract_heading_level(style_name) if is_heading else None
        numbering = self._extract_numbering_info(paragraph, style_name)
        spans = self._collect_spans(paragraph)
        text = paragraph.text or ""
        alignment = getattr(paragraph.alignment, "name", None) if paragraph.alignment else None
        language = self._extract_paragraph_language(paragraph)

        metadata: Dict[str, Any] = {
            "section_index": section_index,
            "in_header": in_header,
            "in_footer": in_footer,
            "in_table": in_table,
            "parent_path": ".".join(location_path[:-1]) if len(location_path) > 1 else None,
            "container": location_path[0] if location_path else None,
            "alignment": alignment,
            "language": language,
        }

        paragraph_index = self._extract_index_from_path(location_path, "paragraph")
        base_kwargs = dict(
            kind=paragraph_kind,
            location=tuple(location_path),
            text=text,
            style_name=style_name,
            spans=spans,
            numbering=numbering,
            is_heading=is_heading,
            heading_level=heading_level,
            alignment=alignment,
            language=language,
            metadata=metadata,
        )

        if paragraph_kind is ElementKind.CODE_BLOCK:
            element: DocumentElement = CodeBlockElement(
                **base_kwargs,
                paragraph_index=paragraph_index,
                section_index=section_index,
                in_header=in_header,
                in_footer=in_footer,
                in_table=in_table,
                code_language=self._guess_code_language(style_name),
            )
        else:
            element = ParagraphElement(
                **base_kwargs,
                paragraph_index=paragraph_index,
                section_index=section_index,
                in_header=in_header,
                in_footer=in_footer,
                in_table=in_table,
            )

        image_count = self._attach_inline_images(paragraph, element)
        self._image_count += image_count

        self._paragraph_count += 1
        self._increment_text_statistics(text)

        return element

    def _build_table_element(
        self,
        table: Table,
        *,
        location_path: List[str],
        section_index: Optional[int],
        in_header: bool,
        in_footer: bool,
    ) -> DocumentElement:
        self._table_count += 1

        row_count = len(table.rows)
        column_count = len(table.columns)
        column_widths = self._extract_column_widths(table)

        metadata: Dict[str, Any] = {
            "section_index": section_index,
            "in_header": in_header,
            "in_footer": in_footer,
            "parent_path": ".".join(location_path[:-1]) if len(location_path) > 1 else None,
            "container": location_path[0] if location_path else None,
            "row_count": row_count,
            "column_count": column_count,
            "column_widths": list(column_widths),
        }

        table_element = TableElement(
            kind=ElementKind.TABLE,
            location=tuple(location_path),
            metadata=metadata,
            grid=TableGrid(
                row_count=row_count,
                column_count=column_count,
                column_widths=column_widths,
                has_merged_cells=False,
            ),
            table_index=self._extract_index_from_path(location_path, "table"),
            section_index=section_index,
            in_header=in_header,
            in_footer=in_footer,
        )

        has_merged_cells = False

        for row_index, row in enumerate(table.rows):
            row_path = location_path + [f"row[{row_index}]"]
            row_element = TableRowElement(
                kind=ElementKind.TABLE_ROW,
                location=tuple(row_path),
                metadata={
                    "row_index": row_index,
                    "parent_path": ".".join(row_path[:-1]),
                    "section_index": section_index,
                    "container": metadata["container"],
                },
                row_index=row_index,
                section_index=section_index,
                in_header=in_header,
                in_footer=in_footer,
            )

            for column_index, cell in enumerate(row.cells):
                cell_path = row_path + [f"cell[{column_index}]"]
                cell_element, merged = self._build_table_cell_element(
                    cell,
                    location_path=cell_path,
                    section_index=section_index,
                    in_header=in_header,
                    in_footer=in_footer,
                )
                has_merged_cells = has_merged_cells or merged
                row_element.children.append(cell_element)

            table_element.children.append(row_element)

        table_element.grid.has_merged_cells = has_merged_cells
        table_element.metadata["has_merged_cells"] = has_merged_cells

        return table_element

    def _build_table_cell_element(
        self,
        cell: _Cell,
        *,
        location_path: List[str],
        section_index: Optional[int],
        in_header: bool,
        in_footer: bool,
    ) -> Tuple[TableCellElement, bool]:
        text = "\n".join(paragraph.text for paragraph in cell.paragraphs if paragraph.text)
        grid_span, vertical_merge, shading, width = self._resolve_cell_properties(cell)

        metadata: Dict[str, Any] = {
            "row_index": self._extract_index_from_path(location_path, "row"),
            "column_index": self._extract_index_from_path(location_path, "cell"),
            "parent_path": ".".join(location_path[:-1]),
            "section_index": section_index,
            "in_header": in_header,
            "in_footer": in_footer,
            "container": location_path[0] if location_path else None,
            "paragraph_count": len(cell.paragraphs),
            "grid_span": grid_span,
            "vertical_merge": vertical_merge,
            "shading": shading,
            "width": width,
        }

        cell_element = TableCellElement(
            kind=ElementKind.TABLE_CELL,
            location=tuple(location_path),
            text=text,
            metadata=metadata,
            row_index=metadata["row_index"] or 0,
            column_index=metadata["column_index"] or 0,
            grid_span=grid_span,
            vertical_merge=vertical_merge,
            shading=shading,
            width=width,
            section_index=section_index,
            in_header=in_header,
            in_footer=in_footer,
            in_table=True,
        )

        paragraph_index = 0
        table_index = 0
        has_nested_table = False
        for block in self._iter_block_items(cell):
            if isinstance(block, Paragraph):
                paragraph_path = location_path + [f"paragraph[{paragraph_index}]"]
                paragraph_element = self._build_paragraph_element(
                    block,
                    location_path=paragraph_path,
                    section_index=section_index,
                    in_header=in_header,
                    in_footer=in_footer,
                    in_table=True,
                )
                cell_element.children.append(paragraph_element)
                paragraph_index += 1
            elif isinstance(block, Table):
                nested_table_path = location_path + [f"table[{table_index}]"]
                nested_table_element = self._build_table_element(
                    block,
                    location_path=nested_table_path,
                    section_index=section_index,
                    in_header=in_header,
                    in_footer=in_footer,
                )
                cell_element.children.append(nested_table_element)
                has_nested_table = True
                table_index += 1

        cell_element.metadata["has_nested_tables"] = has_nested_table

        merged = grid_span > 1 or (vertical_merge is not None)
        return cell_element, merged

    def _collect_spans(self, paragraph: Paragraph) -> List[InlineSpan]:
        spans: List[InlineSpan] = []
        cursor = 0
        for run in paragraph.runs:
            text = run.text or ""
            if text == "":
                continue
            start_index = cursor
            cursor += len(text)
            spans.append(
                InlineSpan(
                    text=text,
                    bold=bool(run.bold),
                    italic=bool(run.italic),
                    underline=bool(run.underline),
                    strike=bool(run.font.strike) if run.font is not None else False,
                    style_name=self._safe_style_name(run.style),
                    start_index=start_index,
                    end_index=cursor,
                )
            )
        return spans

    def _attach_inline_images(self, paragraph: Paragraph, parent_element: DocumentElement) -> int:
        image_count = 0
        blip_tag = qn("a:blip")
        embed_attr = qn("r:embed")
        for run_index, run in enumerate(paragraph.runs):
            blip_iter = (element for element in run._element.iter() if element.tag == blip_tag)
            for image_index, blip in enumerate(blip_iter):
                try:
                    relationship_id = blip.get(embed_attr)
                    related_part = (
                        paragraph.part.related_parts.get(relationship_id) if relationship_id else None
                    )
                    
                    # Safely get image dimensions with error handling for unrecognized images
                    width_px = None
                    height_px = None
                    if related_part:
                        try:
                            image_obj = getattr(related_part, "image", None)
                            if image_obj:
                                width_px = self._safe_int(getattr(image_obj, "width", None))
                                height_px = self._safe_int(getattr(image_obj, "height", None))
                        except Exception as img_error:
                            # Handle UnrecognizedImageError and other image processing errors
                            LOGGER.warning(f"Failed to process image dimensions for image {image_index} in run {run_index}: {img_error}")
                            # Continue without dimensions - this is not critical
                    
                    descriptor = ImageDescriptor(
                        relationship_id=relationship_id,
                        filename=self._derive_image_filename(related_part),
                        content_type=getattr(related_part, "content_type", None),
                        width_px=width_px,
                        height_px=height_px,
                    )
                    image_location = tuple(
                        list(parent_element.location) + [f"run[{run_index}]", f"image[{image_index}]"]
                    )
                    image_metadata: Dict[str, Any] = {
                        "parent_path": ".".join(parent_element.location),
                        "run_index": run_index,
                        "content_type": descriptor.content_type,
                        "relationship_id": descriptor.relationship_id,
                    }
                    image_element = ImageElement(
                        kind=ElementKind.IMAGE,
                        location=image_location,
                        metadata=image_metadata,
                        descriptor=descriptor,
                        run_index=run_index,
                        position_path=tuple(list(parent_element.location) + [f"run[{run_index}]"]),
                    )
                    parent_element.children.append(image_element)
                    image_count += 1
                except Exception as e:
                    # Log and skip problematic images instead of crashing the entire process
                    LOGGER.warning(f"Failed to process image {image_index} in run {run_index}: {e}")
                    continue
        return image_count

    def _iter_block_items(self, container: Any) -> Iterator[Paragraph | Table]:
        """Iterate through block items with robust error handling for unusual DOCX structures."""
        try:
            if isinstance(container, DocxDocument):
                parent_element = container.element.body
            elif isinstance(container, _Cell):
                parent_element = container._tc
            elif hasattr(container, "element"):
                parent_element = container.element
            elif hasattr(container, "_element"):
                parent_element = container._element
            else:
                # Robust fallback for unsupported container types
                LOGGER.warning(f"Unsupported container type: {type(container)!r}, attempting fallback")
                if hasattr(container, 'paragraphs'):
                    for para in container.paragraphs:
                        if hasattr(para, 'text'):
                            yield para
                if hasattr(container, 'tables'):
                    for table in container.tables:
                        yield table
                return

            # Robust iteration with error handling for malformed XML
            for child in parent_element.iterchildren():
                try:
                    if isinstance(child, CT_P):
                        paragraph = Paragraph(child, container)
                        # Validate paragraph before yielding
                        if hasattr(paragraph, 'text'):
                            yield paragraph
                    elif isinstance(child, CT_Tbl):
                        table = Table(child, container)
                        # Validate table before yielding
                        if hasattr(table, 'rows'):
                            yield table
                    else:
                        # Handle unknown element types gracefully
                        LOGGER.debug(f"Skipping unknown element type: {child.tag}")
                        continue
                except Exception as e:
                    # Log and skip problematic elements instead of failing completely
                    LOGGER.warning(f"Failed to process element {getattr(child, 'tag', 'unknown')}: {e}")
                    continue
                    
        except Exception as e:
            LOGGER.error(f"Critical error in _iter_block_items: {e}")
            # Ultimate fallback - try to extract whatever we can
            try:
                if hasattr(container, 'paragraphs'):
                    for para in container.paragraphs:
                        try:
                            if para.text.strip():
                                yield para
                        except Exception:
                            continue
            except Exception:
                pass  # If even the fallback fails, yield nothing rather than crash

    def _extract_numbering_info(
        self, paragraph: Paragraph, style_name: Optional[str]
    ) -> Optional[NumberingInfo]:
        p = paragraph._p
        p_pr = p.pPr if p is not None else None
        num_pr = getattr(p_pr, "numPr", None) if p_pr is not None else None

        level = self._safe_int(getattr(num_pr.ilvl, "val", None)) if num_pr is not None else None
        num_id = self._safe_int(getattr(num_pr.numId, "val", None)) if num_pr is not None else None
        num_fmt_val = getattr(getattr(num_pr, "numFmt", None), "val", None) if num_pr is not None else None

        is_ordered: Optional[bool] = None
        if num_fmt_val is not None:
            lowered_fmt = str(num_fmt_val).lower()
            ordered_formats = {"decimal", "lowerletter", "upperletter", "lowerroman", "upperroman"}
            bullet_formats = {"bullet", "none"}
            if lowered_fmt in ordered_formats:
                is_ordered = True
            elif lowered_fmt in bullet_formats:
                is_ordered = False

        if is_ordered is None and style_name:
            lowered_style = style_name.lower()
            if "number" in lowered_style:
                is_ordered = True
            elif "bullet" in lowered_style:
                is_ordered = False

        if is_ordered is not None and level is None:
            level = 0

        if num_pr is None and is_ordered is None:
            return None

        num_format = str(num_fmt_val) if num_fmt_val is not None else None
        return NumberingInfo(
            level=level,
            num_id=num_id,
            num_format=num_format,
            is_ordered=is_ordered,
        )

    def _extract_core_properties(self) -> Dict[str, Optional[str]]:
        props = self._document.core_properties
        property_names = [
            "author",
            "category",
            "comments",
            "content_status",
            "identifier",
            "keywords",
            "language",
            "last_modified_by",
            "revision",
            "subject",
            "title",
            "version",
            "created",
            "modified",
            "last_printed",
        ]
        result: Dict[str, Optional[str]] = {}
        for name in property_names:
            value = getattr(props, name, None)
            if value is None:
                result[name] = None
            elif hasattr(value, "isoformat"):
                result[name] = value.isoformat()  # type: ignore[arg-type]
            else:
                result[name] = str(value)
        return result

    def _has_populated_header(self) -> bool:
        return any(
            paragraph.text.strip()
            for section in self._document.sections
            for paragraph in section.header.paragraphs
        )

    def _has_populated_footer(self) -> bool:
        return any(
            paragraph.text.strip()
            for section in self._document.sections
            for paragraph in section.footer.paragraphs
        )

    def _count_elements_recursive(self, elements: List[DocumentElement]) -> int:
        total = 0
        for element in elements:
            total += 1
            if element.children:
                total += self._count_elements_recursive(element.children)
        return total

    def _increment_text_statistics(self, text: str) -> None:
        if not text:
            return
        words = text.split()
        self._word_count += len(words)
        self._character_count += len(text)

    @staticmethod
    def _resolve_paragraph_kind(paragraph: Paragraph, style_name: Optional[str]) -> ElementKind:
        if style_name:
            lowered = style_name.lower()
            if "code" in lowered or "preformatted" in lowered or "mono" in lowered:
                return ElementKind.CODE_BLOCK
        style = getattr(paragraph.style, "type", None)
        if style == WD_STYLE_TYPE.PARAGRAPH and style_name and "code" in style_name.lower():
            return ElementKind.CODE_BLOCK
        return ElementKind.PARAGRAPH

    @staticmethod
    def _is_heading(paragraph: Paragraph, style_name: Optional[str]) -> bool:
        if style_name and style_name.lower().startswith("heading"):
            return True
        style = getattr(paragraph.style, "type", None)
        return style == WD_STYLE_TYPE.PARAGRAPH and getattr(paragraph.style, "is_heading", False)

    @staticmethod
    def _extract_heading_level(style_name: Optional[str]) -> Optional[int]:
        if not style_name:
            return None
        digits = "".join(ch for ch in style_name if ch.isdigit())
        if digits:
            try:
                return int(digits)
            except ValueError:
                return None
        return None

    @staticmethod
    def _guess_code_language(style_name: Optional[str]) -> Optional[str]:
        if not style_name:
            return None
        lowered = style_name.lower()
        known_languages = {
            "python",
            "javascript",
            "typescript",
            "java",
            "c#",
            "c++",
            "ruby",
            "go",
            "rust",
            "sql",
            "bash",
            "shell",
            "powershell",
        }
        for language in known_languages:
            if language in lowered:
                return language
        if "(" in style_name and ")" in style_name:
            start = style_name.find("(") + 1
            end = style_name.find(")", start)
            candidate = style_name[start:end].strip()
            if candidate:
                return candidate.lower()
        return None

    @staticmethod
    def _extract_paragraph_language(paragraph: Paragraph) -> Optional[str]:
        p = paragraph._p
        p_pr = getattr(p, "pPr", None)
        if p_pr is not None:
            r_pr = getattr(p_pr, "rPr", None)
            lang = getattr(r_pr, "lang", None)
            if lang is not None:
                val = getattr(lang, "val", None)
                if val:
                    return str(val)
        for run in paragraph.runs:
            run_element = getattr(run, "_r", None)
            if run_element is None:
                continue
            r_pr = getattr(run_element, "rPr", None)
            if r_pr is None:
                continue
            lang = getattr(r_pr, "lang", None)
            if lang is None:
                continue
            val = getattr(lang, "val", None)
            if val:
                return str(val)
        return None

    @staticmethod
    def _extract_column_widths(table: Table) -> Tuple[Optional[int], ...]:
        widths: List[Optional[int]] = []
        tbl_grid = getattr(table._tbl, "tblGrid", None)
        if tbl_grid is not None and getattr(tbl_grid, "gridCol", None):
            for grid_col in list(tbl_grid.gridCol):
                widths.append(_DocumentElementBuilder._safe_int(getattr(grid_col, "w", None)))
        if not widths:
            widths = [None] * len(table.columns)
        return tuple(widths)

    @staticmethod
    def _resolve_cell_properties(cell: _Cell) -> Tuple[int, Optional[str], Optional[str], Optional[int]]:
        grid_span = 1
        vertical_merge: Optional[str] = None
        shading: Optional[str] = None
        width: Optional[int] = None

        tc_pr = getattr(cell._tc, "tcPr", None)
        if tc_pr is not None:
            grid_span_element = getattr(tc_pr, "gridSpan", None)
            if grid_span_element is not None:
                grid_span = _DocumentElementBuilder._safe_int(grid_span_element.val) or 1
            v_merge = getattr(tc_pr, "vMerge", None)
            if v_merge is not None:
                merge_val = getattr(v_merge, "val", None)
                vertical_merge = str(merge_val) if merge_val is not None else "continue"
            shd = getattr(tc_pr, "shd", None)
            if shd is not None:
                shading = getattr(shd, "fill", None)
            tc_w = getattr(tc_pr, "tcW", None)
            if tc_w is not None:
                width = _DocumentElementBuilder._safe_int(tc_w.w)

        return grid_span, vertical_merge, shading, width

    @staticmethod
    def _derive_image_filename(part: Any) -> Optional[str]:
        if part is None:
            return None
        partname = getattr(part, "partname", None)
        if partname is None:
            return None
        partname_str = str(partname)
        if "/" in partname_str:
            return partname_str.rsplit("/", 1)[-1]
        return partname_str

    @staticmethod
    def _safe_style_name(style: Any) -> Optional[str]:
        return getattr(style, "name", None) if style is not None else None

    @staticmethod
    def _safe_int(value: Any) -> Optional[int]:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _extract_index_from_path(path: List[str], prefix: str) -> Optional[int]:
        for token in reversed(path):
            if token.startswith(prefix):
                start = token.find("[") + 1
                end = token.find("]")
                if start > 0 and end > start:
                    return _DocumentElementBuilder._safe_int(token[start:end])


# Simple approach: Add static methods as class attributes after the class is defined
def _legacy_static_load_document(path: Path, *, include_elements: bool = False) -> DocxDocument | DocumentLoadResult:
    """Static load_document method for backward compatibility."""
    resolved_path = Path(path)
    if not resolved_path.exists():
        raise FileNotFoundError(f"Document not found at {resolved_path}")

    LOGGER.debug("Loading DOCX document from %s", resolved_path)
    document = Document(str(resolved_path))

    if include_elements:
        builder = _DocumentElementBuilder(document)
        elements = builder.build()
        metadata = builder.build_metadata()
        metadata.statistics["source_path"] = str(resolved_path)
        return DocumentLoadResult(document=document, elements=elements, metadata=metadata)
    return document

def _legacy_static_collect_elements(document: DocxDocument) -> Tuple[List[DocumentElement], DocumentMetadata]:
    """Static collect_elements method for backward compatibility."""
    builder = _DocumentElementBuilder(document)
    elements = builder.build()
    metadata = builder.build_metadata()
    return elements, metadata

# Add static methods to the class for backward compatibility
# Use a different approach that preserves instance methods
setattr(DocxLoader, '_original_load_document', DocxLoader.load_document)
setattr(DocxLoader, '_original_collect_elements', DocxLoader.collect_elements)

def _hybrid_load_document(cls_or_self, *args, **kwargs):
    """Hybrid method that works as both static and instance method."""
    if isinstance(cls_or_self, DocxLoader):
        # Called as instance method
        return cls_or_self._original_load_document(*args, **kwargs)
    else:
        # Called as static method (cls_or_self is the path argument)
        return _legacy_static_load_document(cls_or_self, *args, **kwargs)

def _hybrid_collect_elements(cls_or_self, *args, **kwargs):
    """Hybrid method that works as both static and instance method."""
    if isinstance(cls_or_self, DocxLoader):
        # Called as instance method
        return cls_or_self._original_collect_elements(*args, **kwargs)
    else:
        # Called as static method (cls_or_self is the document argument)
        return _legacy_static_collect_elements(cls_or_self, *args, **kwargs)

# Replace the methods
DocxLoader.load_document = _hybrid_load_document
DocxLoader.collect_elements = _hybrid_collect_elements


__all__ = [
    "DocxLoader",
    "DocxLoaderLegacy",
    "_DocumentElementBuilder",
]