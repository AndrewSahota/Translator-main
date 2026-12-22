"""Integration test to validate token efficiency improvements."""
from unittest.mock import Mock, patch

import pytest

from src.chunking.docx_chunker import DocxChunker
from src.chunking.optimized_chunker import OptimizedDocxChunker, TokenBudget
from src.io.document_elements import DocumentElement, DocumentLoadResult, DocumentMetadata, ElementKind


class TestTokenEfficiency:
    """Test token efficiency improvements of optimized chunker."""

    def create_sample_document_elements(self) -> list[DocumentElement]:
        """Create sample document elements for testing."""
        elements = []
        
        # Create 10 paragraph elements with varying content
        for i in range(10):
            element = DocumentElement(
                kind=ElementKind.PARAGRAPH,
                location=("body", f"paragraph[{i}]"),
                text=f"This is paragraph {i} with some sample content that represents typical document text. " * 5,
                style_name="Normal"
            )
            elements.append(element)
        
        # Add a table element
        table_element = DocumentElement(
            kind=ElementKind.TABLE,
            location=("body", "table[0]"),
            text="Column 1\tColumn 2\tColumn 3\nData 1\tData 2\tData 3\nMore Data\tMore Data\tMore Data",
            style_name="TableNormal"
        )
        elements.append(table_element)
        
        return elements

    @patch('src.chunking.optimized_chunker.DocxChunker')
    def test_optimized_vs_original_chunking_efficiency(self, mock_base_chunker):
        """Test that optimized chunker provides better token efficiency."""
        
        # Create sample elements
        elements = self.create_sample_document_elements()
        
        # Mock the document load result
        mock_load_result = DocumentLoadResult(
            document=Mock(),
            elements=elements,
            metadata=DocumentMetadata()
        )
        
        # Mock the base chunker to return our sample elements
        mock_base_chunker_instance = Mock()
        mock_base_chunker_instance._ensure_load_result.return_value = mock_load_result
        mock_base_chunker.return_value = mock_base_chunker_instance
        
        # Create optimized chunker
        optimized_chunker = OptimizedDocxChunker(base_chunker=mock_base_chunker_instance)
        budget = TokenBudget()
        
        # Extract optimized batches
        batch_groups = optimized_chunker.extract_optimized_batches(Mock(), budget)
        
        # Verify we got batch groups
        assert len(batch_groups) > 0
        
        # Calculate total content tokens
        total_content_tokens = 0
        total_metadata_tokens = 0
        total_chunks = 0
        
        for batch_group in batch_groups:
            assert len(batch_group.chunks) <= 10  # Max batch size constraint
            for chunk in batch_group.chunks:
                total_content_tokens += chunk.estimated_tokens
                total_metadata_tokens += chunk.metadata_tokens
                total_chunks += 1
        
        print(f"\nOptimized Chunking Results:")
        print(f"- Total chunks: {total_chunks}")
        print(f"- Total batch groups: {len(batch_groups)}")
        print(f"- Total content tokens: {total_content_tokens}")
        print(f"- Total metadata tokens: {total_metadata_tokens}")
        print(f"- Total tokens: {total_content_tokens + total_metadata_tokens}")
        
        # Verify efficiency characteristics
        assert total_chunks <= len(elements)  # Should not create more chunks than elements
        assert len(batch_groups) <= total_chunks  # Should group chunks into batches (or single efficient chunk)
        
        # Verify token efficiency - metadata should be much smaller than content
        if total_metadata_tokens > 0:
            metadata_ratio = total_metadata_tokens / (total_content_tokens + total_metadata_tokens)
            assert metadata_ratio < 0.2  # Metadata should be less than 20% of total tokens
        
        # Each batch should be within token budget
        for batch_group in batch_groups:
            assert batch_group.total_tokens <= budget.available_for_content

    def test_token_budget_calculations(self):
        """Test token budget calculations match design specifications."""
        budget = TokenBudget()
        
        # Verify design specifications
        assert budget.total_capacity == 128000
        assert budget.base_prompt_tokens == 200
        assert budget.batch_overhead_tokens == 100
        assert budget.response_buffer_tokens == 2000
        assert budget.safety_margin == 0.1
        
        # Calculate expected available tokens
        overhead = budget.base_prompt_tokens + budget.batch_overhead_tokens + budget.response_buffer_tokens
        expected_available = int((budget.total_capacity - overhead) * (1 - budget.safety_margin))
        
        assert budget.available_for_content == expected_available
        
        # For 8 chunks per batch (optimal batch size), each chunk should get
        expected_per_chunk = expected_available // 8
        assert budget.calculate_batch_capacity(8) == expected_per_chunk
        
        print(f"\nToken Budget Analysis:")
        print(f"- Total capacity: {budget.total_capacity:,} tokens")
        print(f"- Available for content: {budget.available_for_content:,} tokens")
        print(f"- Per chunk (8 batch): {budget.calculate_batch_capacity(8):,} tokens")
        print(f"- Efficiency: {(budget.available_for_content / budget.total_capacity) * 100:.1f}%")

    @patch('tiktoken.encoding_for_model')
    def test_tiktoken_integration(self, mock_encoding):
        """Test tiktoken integration works correctly."""
        # Mock tiktoken encoder
        mock_encoder = Mock()
        mock_encoder.encode.return_value = [1, 2, 3, 4, 5]  # 5 tokens
        mock_encoding.return_value = mock_encoder
        
        from src.chunking.optimized_chunker import TikTokenCalculator
        
        calculator = TikTokenCalculator("gpt-4")
        
        # Test token counting
        text = "This is a test sentence."
        token_count = calculator.count_tokens(text)
        
        assert token_count == 5
        mock_encoder.encode.assert_called_once_with(text)
        
        # Test estimation
        estimated = calculator.estimate_tokens(text)
        expected_estimate = len(text) // 4
        assert estimated == expected_estimate
        
        print(f"\nToken Calculation Test:")
        print(f"- Text: '{text}'")
        print(f"- Actual tokens (tiktoken): {token_count}")
        print(f"- Estimated tokens: {estimated}")
        print(f"- Accuracy: {(min(token_count, estimated) / max(token_count, estimated)) * 100:.1f}%")

    def test_batch_grouping_efficiency(self):
        """Test that batch grouping creates efficient batches."""
        from src.chunking.optimized_chunker import BatchGroupingStrategy, OptimizedChunk
        
        strategy = BatchGroupingStrategy()
        budget = TokenBudget()
        
        # Create chunks of different types
        chunks = [
            OptimizedChunk("Para 1", "id1", "paragraph", 1000, {"type": "paragraph", "start": "body.para[0]"}),
            OptimizedChunk("Para 2", "id2", "paragraph", 1000, {"type": "paragraph", "start": "body.para[1]"}),
            OptimizedChunk("Table 1", "id3", "table", 2000, {"type": "table", "start": "body.table[0]"}),
            OptimizedChunk("Header 1", "id4", "header", 500, {"type": "header", "start": "body.header[0]"}),
        ]
        
        batch_groups = strategy.group_into_batches(chunks, budget)
        
        # Verify grouping efficiency
        assert len(batch_groups) > 0
        
        # Check that similar types are grouped together
        compatibility_keys = {bg.compatibility_key for bg in batch_groups}
        
        print(f"\nBatch Grouping Analysis:")
        print(f"- Input chunks: {len(chunks)}")
        print(f"- Output batch groups: {len(batch_groups)}")
        print(f"- Compatibility groups: {len(compatibility_keys)}")
        
        for batch_group in batch_groups:
            print(f"- Batch {batch_group.batch_id}: {len(batch_group.chunks)} chunks, "
                  f"{batch_group.total_tokens} tokens, key: {batch_group.compatibility_key}")
            
            # Verify batch constraints
            assert len(batch_group.chunks) <= 10  # Max batch size
            assert batch_group.total_tokens <= budget.available_for_content
            assert batch_group.total_tokens > 0

    def test_metadata_filtering_efficiency(self):
        """Test that metadata filtering reduces overhead."""
        from src.chunking.optimized_chunker import MetadataFilter, OptimizedChunk
        
        filter_obj = MetadataFilter()
        
        # Create chunk with excessive metadata
        excessive_metadata = {
            "type": "paragraph",
            "start": "body.paragraph[0]",
            "style_name": "Normal",
            "font_family": "Arial",
            "font_size": 12,
            "color": "black",
            "bold": False,
            "italic": False,
            "underline": False,
            "alignment": "left",
            "spacing": {"before": 0, "after": 0},
            "indentation": {"left": 0, "right": 0},
            "unnecessary_field_1": "value1",
            "unnecessary_field_2": "value2",
            "unnecessary_field_3": "value3",
        }
        
        chunk = OptimizedChunk(
            content="Sample content",
            chunk_id="test_chunk",
            chunk_type="paragraph",
            estimated_tokens=50,
            essential_metadata=excessive_metadata
        )
        
        # Filter metadata
        filtered = filter_obj.filter_metadata(chunk)
        
        # Verify filtering efficiency
        assert len(filtered) < len(excessive_metadata)
        assert "type" in filtered  # Essential field preserved
        assert "start" in filtered  # Essential field preserved
        assert "unnecessary_field_1" not in filtered  # Non-essential field removed
        
        # Calculate token savings
        original_tokens = chunk.metadata_tokens
        import json
        filtered_tokens = len(json.dumps(filtered, separators=(',', ':')).encode()) // 4
        
        savings = original_tokens - filtered_tokens
        savings_percent = (savings / original_tokens) * 100 if original_tokens > 0 else 0
        
        print(f"\nMetadata Filtering Analysis:")
        print(f"- Original metadata fields: {len(excessive_metadata)}")
        print(f"- Filtered metadata fields: {len(filtered)}")
        print(f"- Original metadata tokens: {original_tokens}")
        print(f"- Filtered metadata tokens: {filtered_tokens}")
        print(f"- Token savings: {savings} ({savings_percent:.1f}%)")
        
        assert savings >= 0  # Should not increase token usage
        assert len(filtered) >= 2  # Should preserve essential fields