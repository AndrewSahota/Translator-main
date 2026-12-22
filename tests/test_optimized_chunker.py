"""Tests for the optimized chunking strategy."""
import json
from unittest.mock import Mock, patch

import pytest

from src.chunking.optimized_chunker import (
    BatchGroup,
    BatchGroupingStrategy,
    ChunkCompatibility,
    MetadataFilter,
    OptimizedChunk,
    OptimizedDocxChunker,
    TikTokenCalculator,
    TokenAwareChunker,
    TokenBudget,
    TranslationContext,
)
from src.io.document_elements import DocumentElement, ElementKind


class TestTokenBudget:
    """Test cases for TokenBudget class."""

    def test_token_budget_defaults(self):
        """Test TokenBudget with default values."""
        budget = TokenBudget()
        assert budget.total_capacity == 128000
        assert budget.base_prompt_tokens == 200
        assert budget.batch_overhead_tokens == 100
        assert budget.response_buffer_tokens == 2000
        assert budget.safety_margin == 0.1

    def test_available_for_content_calculation(self):
        """Test calculation of available tokens for content."""
        budget = TokenBudget(
            total_capacity=10000,
            base_prompt_tokens=100,
            batch_overhead_tokens=50,
            response_buffer_tokens=500,
            safety_margin=0.2
        )
        
        # Expected calculation: (10000 - 100 - 50 - 500) * (1 - 0.2) = 9350 * 0.8 = 7480
        expected = int((10000 - 100 - 50 - 500) * 0.8)
        assert budget.available_for_content == expected

    def test_minimum_viable_batch_size(self):
        """Test that minimum viable batch size is enforced."""
        budget = TokenBudget(total_capacity=2000)
        assert budget.available_for_content >= 1000

    def test_calculate_batch_capacity(self):
        """Test batch capacity calculation."""
        budget = TokenBudget()
        available = budget.available_for_content
        
        assert budget.calculate_batch_capacity(8) == available // 8
        assert budget.calculate_batch_capacity(1) == available
        assert budget.calculate_batch_capacity(0) == available  # Edge case


class TestOptimizedChunk:
    """Test cases for OptimizedChunk class."""

    def test_optimized_chunk_creation(self):
        """Test basic OptimizedChunk creation."""
        metadata = {"type": "paragraph", "start": "body.paragraph[0]"}
        chunk = OptimizedChunk(
            content="Sample text content",
            chunk_id="opt_body_1",
            chunk_type="paragraph",
            estimated_tokens=100,
            essential_metadata=metadata
        )
        
        assert chunk.content == "Sample text content"
        assert chunk.chunk_id == "opt_body_1"
        assert chunk.chunk_type == "paragraph"
        assert chunk.estimated_tokens == 100
        assert chunk.essential_metadata == metadata

    def test_metadata_tokens_calculation(self):
        """Test metadata token calculation."""
        metadata = {"type": "paragraph", "start": "body.paragraph[0]"}
        chunk = OptimizedChunk(
            content="Test",
            chunk_id="test",
            chunk_type="paragraph",
            estimated_tokens=10,
            essential_metadata=metadata
        )
        
        # Should calculate based on JSON string length divided by 4
        json_str = json.dumps(metadata, separators=(',', ':'))
        expected_tokens = len(json_str.encode()) // 4
        assert chunk.metadata_tokens == expected_tokens

    def test_batch_context_optional(self):
        """Test that batch_context is optional."""
        chunk = OptimizedChunk(
            content="Test",
            chunk_id="test",
            chunk_type="paragraph",
            estimated_tokens=10,
            essential_metadata={}
        )
        assert chunk.batch_context is None


class TestTikTokenCalculator:
    """Test cases for TikTokenCalculator class."""

    @patch('tiktoken.encoding_for_model')
    def test_tiktoken_calculator_initialization(self, mock_encoding):
        """Test TikTokenCalculator initialization."""
        mock_encoder = Mock()
        mock_encoding.return_value = mock_encoder
        
        calculator = TikTokenCalculator("gpt-3.5-turbo")
        mock_encoding.assert_called_once_with("gpt-3.5-turbo")
        assert calculator.encoder == mock_encoder

    @patch('tiktoken.encoding_for_model')
    def test_count_tokens(self, mock_encoding):
        """Test accurate token counting."""
        mock_encoder = Mock()
        mock_encoder.encode.return_value = [1, 2, 3, 4, 5]  # 5 tokens
        mock_encoding.return_value = mock_encoder
        
        calculator = TikTokenCalculator()
        tokens = calculator.count_tokens("Hello world")
        
        assert tokens == 5
        mock_encoder.encode.assert_called_once_with("Hello world")

    def test_estimate_tokens(self):
        """Test fast token estimation."""
        calculator = TikTokenCalculator()
        
        # Should estimate 4 chars = 1 token
        text = "1234567890123456"  # 16 chars = 4 tokens
        estimated = calculator.estimate_tokens(text)
        assert estimated == 4

    @patch('tiktoken.encoding_for_model')
    def test_count_dict_tokens(self, mock_encoding):
        """Test dictionary token counting."""
        mock_encoder = Mock()
        mock_encoder.encode.return_value = [1, 2, 3]  # 3 tokens for JSON
        mock_encoding.return_value = mock_encoder
        
        calculator = TikTokenCalculator()
        data = {"key": "value"}
        tokens = calculator.count_dict_tokens(data)
        
        assert tokens == 3
        expected_json = json.dumps(data, separators=(',', ':'))
        mock_encoder.encode.assert_called_once_with(expected_json)


class TestTokenAwareChunker:
    """Test cases for TokenAwareChunker class."""

    def test_chunker_initialization(self):
        """Test TokenAwareChunker initialization."""
        calculator = Mock()
        chunker = TokenAwareChunker(calculator)
        
        assert chunker.token_calculator == calculator
        assert chunker.min_chunk_tokens == 200
        assert chunker.max_chunk_tokens == 8000
        assert chunker.optimal_batch_size == 8
        assert chunker.target_batch_tokens == 20000

    def test_build_optimized_chunk(self):
        """Test building optimized chunks from elements."""
        calculator = Mock()
        calculator.estimate_tokens.return_value = 100
        
        chunker = TokenAwareChunker(calculator)
        
        # Create test elements
        element1 = DocumentElement(
            kind=ElementKind.PARAGRAPH,
            location=("body", "paragraph[0]"),
            text="First paragraph text"
        )
        element2 = DocumentElement(
            kind=ElementKind.PARAGRAPH,
            location=("body", "paragraph[1]"),
            text="Second paragraph text"
        )
        
        chunk = chunker._build_optimized_chunk([element1, element2])
        
        assert chunk.content == "First paragraph text\n\nSecond paragraph text"
        assert chunk.chunk_id == "opt_body_2"
        assert chunk.chunk_type == "paragraph"
        assert chunk.estimated_tokens == 100
        assert chunk.essential_metadata["count"] == 2
        assert chunk.essential_metadata["type"] == "paragraph"
        assert chunk.essential_metadata["start"] == "body.paragraph[0]"

    def test_create_token_aware_chunks(self):
        """Test creation of token-aware chunks."""
        calculator = Mock()
        calculator.estimate_tokens.return_value = 10000  # Each element = 10000 tokens (large)
        
        chunker = TokenAwareChunker(calculator)
        budget = TokenBudget()
        
        # Create elements that should be split into chunks due to large token size
        elements = []
        for i in range(5):
            element = DocumentElement(
                kind=ElementKind.PARAGRAPH,
                location=("body", f"paragraph[{i}]"),
                text=f"Paragraph {i} text content"
            )
            elements.append(element)
        
        chunks = chunker._create_token_aware_chunks(elements, budget)
        
        # Should create multiple chunks based on token limits
        assert len(chunks) > 1
        for chunk in chunks:
            assert isinstance(chunk, OptimizedChunk)
            assert chunk.estimated_tokens > 0


class TestBatchGroup:
    """Test cases for BatchGroup class."""

    def test_batch_group_creation(self):
        """Test BatchGroup creation."""
        chunks = [
            OptimizedChunk("content1", "id1", "paragraph", 100, {}),
            OptimizedChunk("content2", "id2", "paragraph", 150, {})
        ]
        
        batch = BatchGroup(chunks=chunks, compatibility_key="paragraph|paragraph|body")
        
        assert len(batch.chunks) == 2
        assert batch.compatibility_key == "paragraph|paragraph|body"
        assert batch.total_tokens == 250  # Auto-calculated
        assert batch.batch_id.startswith("batch_")

    def test_batch_group_custom_values(self):
        """Test BatchGroup with custom values."""
        chunks = [OptimizedChunk("content", "id", "paragraph", 100, {})]
        
        batch = BatchGroup(
            chunks=chunks,
            compatibility_key="test",
            total_tokens=200,
            batch_id="custom_batch"
        )
        
        assert batch.total_tokens == 200
        assert batch.batch_id == "custom_batch"


class TestBatchGroupingStrategy:
    """Test cases for BatchGroupingStrategy class."""

    def test_classify_by_compatibility(self):
        """Test chunk classification by compatibility."""
        strategy = BatchGroupingStrategy()
        
        chunks = [
            OptimizedChunk("content1", "id1", "paragraph", 100, {
                "type": "paragraph", "start": "body.paragraph[0]"
            }),
            OptimizedChunk("content2", "id2", "paragraph", 100, {
                "type": "paragraph", "start": "body.paragraph[1]"
            }),
            OptimizedChunk("content3", "id3", "table", 100, {
                "type": "table", "start": "body.table[0]"
            })
        ]
        
        groups = strategy._classify_by_compatibility(chunks)
        
        # Should have 2 groups: paragraph and table
        assert len(groups) == 2
        paragraph_key = "paragraph|paragraph|body"
        table_key = "table|table|body"
        
        assert paragraph_key in groups
        assert table_key in groups
        assert len(groups[paragraph_key]) == 2
        assert len(groups[table_key]) == 1

    def test_create_batches_for_group(self):
        """Test batch creation for compatibility groups."""
        strategy = BatchGroupingStrategy()
        budget = TokenBudget()
        
        # Create chunks that fit in one batch
        chunks = [
            OptimizedChunk("content1", "id1", "paragraph", 1000, {}),
            OptimizedChunk("content2", "id2", "paragraph", 1000, {})
        ]
        
        batches = strategy._create_batches_for_group(chunks, "paragraph|paragraph|body", budget)
        
        assert len(batches) == 1
        assert len(batches[0].chunks) == 2
        assert batches[0].total_tokens == 2000

    def test_group_into_batches_integration(self):
        """Test full batch grouping integration."""
        strategy = BatchGroupingStrategy()
        budget = TokenBudget()
        
        chunks = [
            OptimizedChunk("content1", "id1", "paragraph", 1000, {
                "type": "paragraph", "start": "body.paragraph[0]"
            }),
            OptimizedChunk("content2", "id2", "paragraph", 1000, {
                "type": "paragraph", "start": "body.paragraph[1]"
            })
        ]
        
        batch_groups = strategy.group_into_batches(chunks, budget)
        
        assert len(batch_groups) >= 1
        assert all(isinstance(batch, BatchGroup) for batch in batch_groups)


class TestMetadataFilter:
    """Test cases for MetadataFilter class."""

    def test_filter_metadata_paragraph(self):
        """Test metadata filtering for paragraph chunks."""
        filter_obj = MetadataFilter()
        
        chunk = OptimizedChunk(
            content="test",
            chunk_id="test",
            chunk_type="paragraph",
            estimated_tokens=10,
            essential_metadata={
                "type": "paragraph",
                "start": "body.paragraph[0]",
                "extra": "should_be_filtered"
            }
        )
        
        filtered = filter_obj.filter_metadata(chunk)
        
        assert filtered == {"type": "paragraph", "start": "body.paragraph[0]"}
        assert "extra" not in filtered

    def test_filter_metadata_table(self):
        """Test metadata filtering for table chunks."""
        filter_obj = MetadataFilter()
        
        chunk = OptimizedChunk(
            content="test",
            chunk_id="test",
            chunk_type="table",
            estimated_tokens=10,
            essential_metadata={
                "type": "table",
                "start": "body.table[0]",
                "rows": 3,
                "cols": 2,
                "extra": "should_be_filtered"
            }
        )
        
        filtered = filter_obj.filter_metadata(chunk)
        
        expected_fields = ["type", "start", "rows", "cols"]
        for field in expected_fields:
            assert field in filtered
        assert "extra" not in filtered

    def test_filter_metadata_unknown_type(self):
        """Test metadata filtering for unknown chunk types."""
        filter_obj = MetadataFilter()
        
        chunk = OptimizedChunk(
            content="test",
            chunk_id="test",
            chunk_type="unknown",
            estimated_tokens=10,
            essential_metadata={
                "type": "unknown",
                "start": "body.unknown[0]",
                "extra": "should_be_filtered"
            }
        )
        
        filtered = filter_obj.filter_metadata(chunk)
        
        # Should default to paragraph fields
        assert filtered == {"type": "unknown", "start": "body.unknown[0]"}


class TestTranslationContext:
    """Test cases for TranslationContext class."""

    def test_find_relevant_terms(self):
        """Test finding relevant glossary terms in content."""
        context = TranslationContext(
            glossary={"hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "world": "ਸੰਸਾਰ", "test": "ਟੈਸਟ"},
            previous_translations=[],
            section_context=None
        )
        
        content = "Hello world, this is a test"
        relevant = context._find_relevant_terms(content)
        
        assert len(relevant) == 3
        assert "hello" in relevant
        assert "world" in relevant
        assert "test" in relevant

    def test_find_relevant_terms_limit(self):
        """Test that relevant terms are limited to prevent context bloat."""
        glossary = {f"term{i}": f"translation{i}" for i in range(10)}
        context = TranslationContext(
            glossary=glossary,
            previous_translations=[],
            section_context=None
        )
        
        # Content with all terms
        content = " ".join(f"term{i}" for i in range(10))
        relevant = context._find_relevant_terms(content)
        
        assert len(relevant) <= 5  # Should be limited to 5

    def test_get_relevant_context(self):
        """Test getting relevant context for a chunk."""
        context = TranslationContext(
            glossary={"hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "world": "ਸੰਸਾਰ"},
            previous_translations=[],
            section_context=None
        )
        
        chunk = OptimizedChunk(
            content="Hello world",
            chunk_id="test",
            chunk_type="paragraph",
            estimated_tokens=10,
            essential_metadata={}
        )
        
        context_str = context.get_relevant_context(chunk)
        
        assert "Key terms:" in context_str
        assert "hello" in context_str
        assert "world" in context_str


class TestOptimizedDocxChunker:
    """Test cases for OptimizedDocxChunker class."""

    def test_chunker_initialization(self):
        """Test OptimizedDocxChunker initialization."""
        chunker = OptimizedDocxChunker()
        
        assert chunker.base_chunker is not None
        assert chunker.token_calculator is not None
        assert chunker.token_aware_chunker is not None
        assert chunker.metadata_filter is not None

    def test_chunker_with_custom_base(self):
        """Test OptimizedDocxChunker with custom base chunker."""
        base_chunker = Mock()
        chunker = OptimizedDocxChunker(base_chunker=base_chunker)
        
        assert chunker.base_chunker == base_chunker

    @patch('src.chunking.optimized_chunker.DocxChunker')
    def test_convert_to_legacy_chunk(self, mock_base_chunker):
        """Test conversion to legacy chunk format."""
        chunker = OptimizedDocxChunker()
        
        opt_chunk = OptimizedChunk(
            content="Test content",
            chunk_id="opt_body_1",
            chunk_type="paragraph",
            estimated_tokens=50,
            essential_metadata={
                "type": "paragraph",
                "start": "body.paragraph[0]"
            }
        )
        
        legacy_chunk = chunker._convert_to_legacy_chunk(opt_chunk)
        
        assert legacy_chunk.text == "Test content"
        assert legacy_chunk.id == "opt_body_1"
        assert legacy_chunk.chunk_type.value == "paragraph"
        assert legacy_chunk.metadata["token_optimized"] is True
        assert legacy_chunk.metadata["estimated_tokens"] == 50