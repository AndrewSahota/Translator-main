"""Data models describing document chunks extracted from DOCX files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

_PATH_INDEX_RE = re.compile(r"\[(\d+)\]$")


class ChunkType(str, Enum):
    """Enumerates the supported logical chunk categories within a DOCX document."""

    PARAGRAPH = "paragraph"
    TABLE = "table"
    TABLE_CELL = "table_cell"
    HEADER = "header"
    FOOTER = "footer"
    LIST_ITEM = "list_item"
    IMAGE = "image"
    CODE = "code"
    METADATA = "metadata"


@dataclass(frozen=True)
class Chunk:
    """Immutable representation of a logical document segment."""

    id: str
    text: str
    chunk_type: ChunkType
    location_path: Tuple[str, ...]
    style_name: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    chunk_id: Optional[str] = None
    hierarchy_path: Optional[Sequence[str]] = None
    sequence_index: Optional[int] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", self._normalize_identifier(self.id, field_name="id"))
        object.__setattr__(self, "text", self._normalize_text(self.text))
        normalized_location = self._normalize_path(self.location_path, field_name="location_path")
        object.__setattr__(self, "location_path", normalized_location)

        normalized_style = self._normalize_optional_string(self.style_name)
        object.__setattr__(self, "style_name", normalized_style)

        normalized_hierarchy = (
            self._normalize_path(self.hierarchy_path, field_name="hierarchy_path")
            if self.hierarchy_path is not None
            else normalized_location
        )
        object.__setattr__(self, "hierarchy_path", normalized_hierarchy)

        derived_chunk_id = (
            self.chunk_id if self.chunk_id is not None else ".".join(normalized_hierarchy)
        )
        object.__setattr__(
            self,
            "chunk_id",
            self._normalize_identifier(derived_chunk_id, field_name="chunk_id"),
        )

        object.__setattr__(
            self,
            "sequence_index",
            self._normalize_sequence_index(self.sequence_index, normalized_hierarchy),
        )

        normalized_metadata = self._normalize_metadata(self.metadata, self.style_name)
        object.__setattr__(self, "metadata", normalized_metadata)

    def with_text(self, new_text: str) -> "Chunk":
        """Return a copy of this chunk with the provided text substituted."""
        return replace(self, text=new_text)

    @staticmethod
    def _normalize_identifier(value: str, *, field_name: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be a string, received {type(value)!r}.")
        normalized = value.strip()
        if not normalized:
            raise ValueError(f"{field_name} cannot be empty.")
        return normalized

    @staticmethod
    def _normalize_optional_string(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise TypeError(f"text must be a string, received {type(value)!r}.")
        return value

    @staticmethod
    def _normalize_path(value: Sequence[str] | Tuple[str, ...], *, field_name: str) -> Tuple[str, ...]:
        if value is None:
            raise ValueError(f"{field_name} cannot be None.")
        normalized: List[str] = []
        for segment in value:
            if not isinstance(segment, str):
                raise TypeError(
                    f"{field_name} members must be strings, received {type(segment)!r}."
                )
            trimmed = segment.strip()
            if not trimmed:
                raise ValueError(f"{field_name} members cannot be empty strings.")
            normalized.append(trimmed)
        if not normalized:
            raise ValueError(f"{field_name} cannot be empty.")
        return tuple(normalized)

    @staticmethod
    def _normalize_sequence_index(
        sequence_index: Optional[int],
        hierarchy_path: Tuple[str, ...],
    ) -> int:
        if sequence_index is not None:
            if not isinstance(sequence_index, int):
                raise TypeError("sequence_index must be an integer.")
            if sequence_index < 0:
                raise ValueError("sequence_index cannot be negative.")
            return sequence_index
        return Chunk._derive_sequence_index(hierarchy_path)

    @staticmethod
    def _derive_sequence_index(hierarchy_path: Tuple[str, ...]) -> int:
        for segment in reversed(hierarchy_path):
            match = _PATH_INDEX_RE.search(segment)
            if match:
                return int(match.group(1))
        return 0

    @staticmethod
    def _normalize_metadata(
        metadata: Optional[Mapping[str, Any]],
        style_name: Optional[str],
    ) -> Dict[str, Any]:
        normalized: Dict[str, Any]
        if metadata is None:
            normalized = {}
        elif isinstance(metadata, Mapping):
            normalized = {str(key): value for key, value in metadata.items()}
        else:
            raise TypeError("metadata must be a mapping of string keys to values.")
        if style_name is not None and "style_name" not in normalized:
            normalized["style_name"] = style_name
        return normalized


class ChunkManifest(BaseModel):
    """Ordered manifest describing a collection of document chunks."""

    chunks: List[Chunk] = Field(default_factory=list)
    parents: Dict[str, Optional[str]] = Field(default_factory=dict)
    children: Dict[str, List[str]] = Field(default_factory=dict)

    model_config = ConfigDict(arbitrary_types_allowed=True, validate_assignment=False)

    _index_by_chunk_id: Dict[str, int] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _validate_chunks(cls, manifest: "ChunkManifest") -> "ChunkManifest":
        seen_ids: set[str] = set()
        for chunk in manifest.chunks:
            if chunk.chunk_id in seen_ids:
                raise ValueError(f"Duplicate chunk_id detected: {chunk.chunk_id!r}")
            seen_ids.add(chunk.chunk_id)

        for chunk_id, parent_id in manifest.parents.items():
            if chunk_id not in seen_ids:
                raise ValueError(f"Unknown chunk_id {chunk_id!r} in parents manifest.")
            if parent_id is not None and parent_id not in seen_ids:
                raise ValueError(
                    f"Parent chunk_id {parent_id!r} referenced by {chunk_id!r} is not present."
                )

        for parent_id, child_ids in manifest.children.items():
            if parent_id not in seen_ids:
                raise ValueError(
                    f"Parent chunk_id {parent_id!r} referenced in children map is not present."
                )
            for child_id in child_ids:
                if child_id not in seen_ids:
                    raise ValueError(
                        f"Child chunk_id {child_id!r} referenced by {parent_id!r} is not present."
                    )

        return manifest

    def model_post_init(self, __context: Any) -> None:  # type: ignore[override]
        self._index_by_chunk_id = {
            chunk.chunk_id: index for index, chunk in enumerate(self.chunks)
        }

        for chunk in self.chunks:
            self.parents.setdefault(chunk.chunk_id, None)
            self.children.setdefault(chunk.chunk_id, [])

        for parent_id, child_ids in list(self.children.items()):
            deduped: List[str] = []
            seen_children: set[str] = set()
            for child_id in child_ids:
                if child_id in seen_children:
                    continue
                seen_children.add(child_id)
                deduped.append(child_id)
                self.parents.setdefault(child_id, None)
            self.children[parent_id] = deduped

    def __len__(self) -> int:
        return len(self.chunks)

    def __iter__(self) -> Iterator[Chunk]:
        return iter(self.chunks)

    def by_id(self, chunk_id: str) -> Chunk:
        """Return the chunk associated with the provided identifier."""
        try:
            index = self._index_by_chunk_id[chunk_id]
        except KeyError as exc:  # pragma: no cover - defensive
            raise KeyError(f"No chunk found with id {chunk_id!r}") from exc
        return self.chunks[index]

    def by_index(self, index: int) -> Chunk:
        """Return the chunk located at the provided positional index."""
        return self.chunks[index]

    def iter_by_type(self, *chunk_types: ChunkType | str) -> Iterator[Chunk]:
        """Yield chunks filtered by one or more chunk types preserving order."""
        if not chunk_types:
            yield from self.chunks
            return
        normalized_types: set[ChunkType] = set()
        for chunk_type in chunk_types:
            if isinstance(chunk_type, ChunkType):
                normalized_types.add(chunk_type)
            else:
                normalized_types.add(ChunkType(chunk_type))
        for chunk in self.chunks:
            if chunk.chunk_type in normalized_types:
                yield chunk

    def parent_of(self, chunk_id: str) -> Optional[str]:
        """Return the parent chunk_id for the supplied chunk, if any."""
        return self.parents.get(chunk_id)

    def children_of(self, chunk_id: str) -> Tuple[str, ...]:
        """Return the ordered child chunk_ids for the supplied chunk."""
        return tuple(self.children.get(chunk_id, []))