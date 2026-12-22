"""Optimized chunking strategy for large document translation with token efficiency."""
from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, Sequence, Union

import tiktoken
from docx.document import Document as DocxDocument

from src.chunking.docx_chunker import DocxChunker
from src.io.document_elements import DocumentElement, DocumentLoadResult
from src.models.chunk import Chunk


@dataclass
class TokenBudget:
    """Represents available token capacity for batch operations."""
    total_capacity: int = 128000  # GPT-4 context window
    base_prompt_tokens: int = 200  # System prompt
    batch_overhead_tokens: int = 100  # Batch formatting
    response_buffer_tokens: int = 2000  # Translation response
    safety_margin: float = 0.1  # 10% safety buffer
    
    @property
    def available_for_content(self) -> int:
        """Calculate tokens available for actual content."""
        overhead = self.base_prompt_tokens + self.batch_overhead_tokens + self.response_buffer_tokens
        usable = int((self.total_capacity - overhead) * (1 - self.safety_margin))
        return max(usable, 1000)  # Minimum viable batch size
    
    def calculate_batch_capacity(self, chunk_count: int) -> int:
        """Calculate optimal content tokens per chunk in a batch."""
        return self.available_for_content // max(chunk_count, 1)


@dataclass
class OptimizedChunk:
    """Token-aware chunk with minimal metadata."""
    content: str
    chunk_id: str
    chunk_type: str
    estimated_tokens: int
    essential_metadata: Dict[str, Any]
    batch_context: Optional[str] = None
    
    @property
    def metadata_tokens(self) -> int:
        """Calculate tokens used by metadata."""
        return len(json.dumps(self.essential_metadata, separators=(',', ':')).encode()) // 4


class TokenCalculator(Protocol):
    """Interface for token counting operations."""
    def count_tokens(self, text: str) -> int: ...
    def estimate_tokens(self, text: str) -> int: ...
    def count_dict_tokens(self, data: Dict) -> int: ...


class TikTokenCalculator:
    """Production token calculator using tiktoken."""
    
    def __init__(self, model_name: str = "gpt-4"):
        self.encoder = tiktoken.encoding_for_model(model_name)
    
    def count_tokens(self, text: str) -> int:
        """Accurate token count."""
        return len(self.encoder.encode(text))
    
    def estimate_tokens(self, text: str) -> int:
        """Fast token estimation (4 chars ≈ 1 token)."""
        return len(text) // 4
    
    def count_dict_tokens(self, data: Dict) -> int:
        return self.count_tokens(json.dumps(data, separators=(',', ':')))


class TokenAwareChunker:
    """Dynamic chunker that optimizes for token efficiency."""
    
    def __init__(self, token_calculator: TokenCalculator):
        self.token_calculator = token_calculator
        
        # Adaptive sizing policies
        self.min_chunk_tokens = 200
        self.max_chunk_tokens = 8000  
        self.optimal_batch_size = 8  # Chunks per API call
        self.target_batch_tokens = 20000  # Sweet spot for efficiency
        
    def chunk_with_budget(
        self, 
        elements: List[DocumentElement], 
        budget: TokenBudget
    ) -> List['BatchGroup']:
        """Create optimally-sized chunk batches within token budget."""
        
        # Phase 1: Create token-aware chunks
        chunks = self._create_token_aware_chunks(elements, budget)
        
        # Phase 2: Group into compatible batches
        batch_groups = self._group_into_batches(chunks, budget)
        
        return batch_groups
    
    def _create_token_aware_chunks(
        self, 
        elements: List[DocumentElement],
        budget: TokenBudget
    ) -> List[OptimizedChunk]:
        """Convert elements into optimally-sized chunks."""
        chunks = []
        current_batch = []
        current_tokens = 0
        
        optimal_chunk_size = budget.calculate_batch_capacity(self.optimal_batch_size)
        
        for element in elements:
            element_tokens = self.token_calculator.estimate_tokens(element.text or "")
            
            # Check if we should start a new chunk
            if (current_tokens + element_tokens > optimal_chunk_size and current_batch):
                # Create chunk from current batch
                chunk = self._build_optimized_chunk(current_batch)
                chunks.append(chunk)
                current_batch = [element]
                current_tokens = element_tokens
            else:
                current_batch.append(element)
                current_tokens += element_tokens
        
        # Process final batch
        if current_batch:
            chunks.append(self._build_optimized_chunk(current_batch))
            
        return chunks
    
    def _build_optimized_chunk(self, elements: List[DocumentElement]) -> OptimizedChunk:
        """Build optimized chunk with minimal metadata."""
        content_parts = [elem.text for elem in elements if elem.text]
        content = "\n\n".join(content_parts)
        
        # Generate efficient ID
        first_location = elements[0].location if elements else ("unknown",)
        chunk_id = f"opt_{first_location[0]}_{len(elements)}"
        
        # Minimal essential metadata
        essential_metadata = {
            "count": len(elements),
            "type": elements[0].kind.value if elements else "mixed",
            "start": ".".join(first_location)
        }
        
        estimated_tokens = self.token_calculator.estimate_tokens(content)
        
        return OptimizedChunk(
            content=content,
            chunk_id=chunk_id,
            chunk_type=elements[0].kind.value if elements else "paragraph",
            estimated_tokens=estimated_tokens,
            essential_metadata=essential_metadata
        )
    
    def _group_into_batches(self, chunks: List[OptimizedChunk], budget: TokenBudget) -> List['BatchGroup']:
        """Group chunks into compatible batches."""
        strategy = BatchGroupingStrategy()
        return strategy.group_into_batches(chunks, budget)


class ChunkCompatibility(Enum):
    """Defines chunk grouping compatibility rules."""
    SAME_TYPE = "same_type"
    SAME_SECTION = "same_section"
    SAME_STYLE = "same_style"
    MIXED_COMPATIBLE = "mixed"


@dataclass
class BatchGroup:
    """Group of compatible chunks for batch processing."""
    chunks: List[OptimizedChunk]
    compatibility_key: str
    shared_context: Optional[Dict] = None
    total_tokens: int = 0
    batch_id: str = ""
    
    def __post_init__(self):
        if not self.batch_id:
            self.batch_id = f"batch_{hash(self.compatibility_key) % 10000}"
        if not self.total_tokens:
            self.total_tokens = sum(chunk.estimated_tokens for chunk in self.chunks)


class BatchGroupingStrategy:
    """Strategy for grouping compatible chunks into efficient batches."""
    
    def group_into_batches(
        self,
        chunks: List[OptimizedChunk],
        budget: TokenBudget
    ) -> List[BatchGroup]:
        """Group chunks into compatible, token-efficient batches."""
        
        # Classify chunks by compatibility
        compatibility_groups = self._classify_by_compatibility(chunks)
        
        # Create optimal batches within each group
        batch_groups = []
        for compatibility_key, compatible_chunks in compatibility_groups.items():
            batches = self._create_batches_for_group(
                compatible_chunks, compatibility_key, budget
            )
            batch_groups.extend(batches)
        
        return batch_groups
    
    def _classify_by_compatibility(
        self, chunks: List[OptimizedChunk]
    ) -> Dict[str, List[OptimizedChunk]]:
        """Classify chunks into compatibility groups."""
        groups = {}
        
        for chunk in chunks:
            # Create compatibility key
            key_parts = [
                chunk.chunk_type,
                chunk.essential_metadata.get("type", "unknown")
            ]
            
            location = chunk.essential_metadata.get("start", "")
            section = location.split(".")[0] if location else "unknown"
            key_parts.append(section)
            
            compatibility_key = "|".join(key_parts)
            
            if compatibility_key not in groups:
                groups[compatibility_key] = []
            groups[compatibility_key].append(chunk)
        
        return groups
    
    def _create_batches_for_group(
        self, chunks: List[OptimizedChunk], compatibility_key: str, budget: TokenBudget
    ) -> List[BatchGroup]:
        """Create optimal batches from compatible chunks."""
        batches = []
        current_batch = BatchGroup(
            chunks=[], compatibility_key=compatibility_key
        )
        
        for chunk in chunks:
            if (len(current_batch.chunks) < 10 and  # Max batch size
                current_batch.total_tokens + chunk.estimated_tokens <= budget.available_for_content):
                current_batch.chunks.append(chunk)
                current_batch.total_tokens += chunk.estimated_tokens
            else:
                if current_batch.chunks:
                    batches.append(current_batch)
                
                current_batch = BatchGroup(
                    chunks=[chunk],
                    compatibility_key=compatibility_key,
                    total_tokens=chunk.estimated_tokens
                )
        
        if current_batch.chunks:
            batches.append(current_batch)
        
        return batches


@dataclass
class MetadataFilter:
    """Filter metadata to include only relevant information."""
    
    ESSENTIAL_FIELDS = {
        "paragraph": ["type", "start"],
        "table": ["type", "start", "rows", "cols"],
        "header": ["type", "start", "level"],
        "list_item": ["type", "start", "level"]
    }
    
    def filter_metadata(self, chunk: OptimizedChunk) -> Dict[str, Any]:
        """Filter metadata to essential fields only."""
        chunk_type = chunk.chunk_type
        essential_fields = self.ESSENTIAL_FIELDS.get(chunk_type, ["type", "start"])
        
        return {
            field: chunk.essential_metadata.get(field)
            for field in essential_fields
            if chunk.essential_metadata.get(field) is not None
        }


@dataclass
class TranslationContext:
    """Maintains translation context across chunks."""
    glossary: Dict[str, str]
    previous_translations: List[str]
    section_context: Optional[str]
    
    def get_relevant_context(self, chunk: OptimizedChunk) -> str:
        """Get context relevant to current chunk."""
        context_parts = []
        
        # Add relevant glossary terms
        relevant_glossary = self._find_relevant_terms(chunk.content)
        if relevant_glossary:
            terms = [f"'{k}' → '{v}'" for k, v in relevant_glossary.items()]
            context_parts.append(f"Key terms: {', '.join(terms[:3])}")
        
        return " | ".join(context_parts)
    
    def _find_relevant_terms(self, content: str) -> Dict[str, str]:
        """Find glossary terms in content."""
        relevant = {}
        content_lower = content.lower()
        
        for term, translation in self.glossary.items():
            if term.lower() in content_lower:
                relevant[term] = translation
                if len(relevant) >= 5:
                    break
        
        return relevant


class OptimizedDocxChunker:
    """New chunker integrating with existing pipeline."""
    
    def __init__(self, base_chunker: Optional[DocxChunker] = None):
        self.base_chunker = base_chunker or DocxChunker()
        self.token_calculator = TikTokenCalculator()
        self.token_aware_chunker = TokenAwareChunker(self.token_calculator)
        self.metadata_filter = MetadataFilter()
        
    def extract_optimized_batches(
        self, document: Union[DocxDocument, DocumentLoadResult], budget: Optional[TokenBudget] = None
    ) -> List[BatchGroup]:
        """Extract optimized batch groups."""
        if budget is None:
            budget = TokenBudget()
        
        # Get elements from existing chunker
        load_result = self.base_chunker._ensure_load_result(document)
        
        # Create optimized batches
        batch_groups = self.token_aware_chunker.chunk_with_budget(
            load_result.elements, budget
        )
        
        return batch_groups
    
    def extract_chunks(self, document: Union[DocxDocument, DocumentLoadResult]) -> List[Chunk]:
        """Backward compatibility method."""
        batch_groups = self.extract_optimized_batches(document)
        
        # Convert to legacy format
        chunks = []
        for batch_group in batch_groups:
            for opt_chunk in batch_group.chunks:
                legacy_chunk = self._convert_to_legacy_chunk(opt_chunk)
                chunks.append(legacy_chunk)
        
        return chunks
    
    def _convert_to_legacy_chunk(self, opt_chunk: OptimizedChunk) -> Chunk:
        """Convert OptimizedChunk to legacy Chunk format for backward compatibility."""
        from src.models.chunk import ChunkType
        
        # Map chunk types
        chunk_type_mapping = {
            "paragraph": ChunkType.PARAGRAPH,
            "table": ChunkType.TABLE,
            "table_cell": ChunkType.TABLE_CELL,
            "header": ChunkType.HEADER,
            "footer": ChunkType.FOOTER,
            "list_item": ChunkType.LIST_ITEM,
            "image": ChunkType.IMAGE,
            "code": ChunkType.CODE,
        }
        
        chunk_type = chunk_type_mapping.get(opt_chunk.chunk_type, ChunkType.PARAGRAPH)
        
        # Build location path from metadata
        start_location = opt_chunk.essential_metadata.get("start", "")
        location_path = tuple(start_location.split(".")) if start_location else ("unknown",)
        
        # Create filtered metadata
        filtered_metadata = self.metadata_filter.filter_metadata(opt_chunk)
        filtered_metadata.update({
            "translatable": True,
            "source_location": start_location,
            "token_optimized": True,
            "estimated_tokens": opt_chunk.estimated_tokens
        })
        
        return Chunk(
            id=opt_chunk.chunk_id,
            text=opt_chunk.content,
            chunk_type=chunk_type,
            location_path=location_path,
            style_name=None,
            metadata=filtered_metadata,
            hierarchy_path=location_path
        )