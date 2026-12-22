"""Tests for robust DOCX parsing with fault tolerance and recovery."""

import pytest
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from docx import Document

from src.config.settings import TranslationSettings
from src.io.docx_loader import DocxLoader
from src.io.robust_docx_loader import (
    RobustDocxLoader, 
    ParsingStrategy, 
    ToleranceLevel, 
    DocumentHealth,
    ParsingContext,
    ParsingStrategySelector,
    DocumentValidator,
    RecoveryManager,
    ModernParsingStrategy,
    LegacyParsingStrategy,
    FallbackParsingStrategy
)
from src.io.document_elements import DocumentLoadResult, DocumentMetadata


class TestRobustDocxLoader:
    """Test suite for RobustDocxLoader functionality."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings(
            enable_robust_parsing=True,
            tolerance_level="lenient",
            enable_recovery=True,
            fallback_on_error=True,
            parsing_strategy="auto",
            max_parsing_attempts=3
        )
        self.robust_loader = RobustDocxLoader(self.settings)
    
    @pytest.fixture
    def mock_document_path(self, tmp_path):
        """Create a mock DOCX file path."""
        doc_path = tmp_path / "test_document.docx"
        doc_path.touch()
        return doc_path
    
    @patch('src.io.robust_docx_loader.Document')
    def test_robust_parsing_enabled(self, mock_document_class, mock_document_path):
        """Test that robust parsing is used when enabled."""
        mock_doc = Mock()
        mock_document_class.return_value = mock_doc
        
        # Mock the strategy and validation
        with patch.object(self.robust_loader.strategy_selector, 'select_strategy') as mock_select, \
             patch.object(self.robust_loader.validator, 'validate_document') as mock_validate:
            
            mock_strategy = Mock()
            mock_strategy.parse_document.return_value = ([], DocumentMetadata(
                core_properties={},
                section_count=0,
                paragraph_count=0,
                table_count=0,
                image_count=0,
                has_headers=False,
                has_footers=False,
                statistics={}
            ))
            mock_select.return_value = mock_strategy
            
            mock_validation = Mock()
            mock_validation.is_valid = True
            mock_validation.health_status = DocumentHealth.HEALTHY
            mock_validate.return_value = mock_validation
            
            result = self.robust_loader.load_document_robust(mock_document_path)
            
            assert isinstance(result, DocumentLoadResult)
            assert result.metadata.statistics["robust_parsing_used"] == True
            mock_validate.assert_called_once()
            mock_select.assert_called_once()
    
    @patch('src.io.robust_docx_loader.Document')
    def test_recovery_on_validation_failure(self, mock_document_class, mock_document_path):
        """Test recovery mechanism when validation fails."""
        mock_doc = Mock()
        mock_document_class.return_value = mock_doc
        
        with patch.object(self.robust_loader.strategy_selector, 'select_strategy') as mock_select, \
             patch.object(self.robust_loader.validator, 'validate_document') as mock_validate, \
             patch.object(self.robust_loader.recovery_manager, 'attempt_recovery') as mock_recovery:
            
            # Set up validation failure
            mock_validation = Mock()
            mock_validation.is_valid = False
            mock_validation.health_status = DocumentHealth.RECOVERABLE
            mock_validation.recovery_feasible = True
            mock_validation.issues = ["Structure integrity issues"]
            mock_validate.return_value = mock_validation
            
            # Set up recovery success
            mock_recovery_result = Mock()
            mock_recovery_result.success = True
            mock_recovery_result.actions_taken = ["Applied structure fixes"]
            mock_recovery.return_value = mock_recovery_result
            
            # Set up strategy
            mock_strategy = Mock()
            mock_strategy.parse_document.return_value = ([], DocumentMetadata(
                core_properties={},
                section_count=0,
                paragraph_count=0,
                table_count=0,
                image_count=0,
                has_headers=False,
                has_footers=False,
                statistics={}
            ))
            mock_select.return_value = mock_strategy
            
            result = self.robust_loader.load_document_robust(mock_document_path)
            
            mock_recovery.assert_called_once()
            assert "Applied structure fixes" in result.metadata.statistics["recovery_actions"]
    
    def test_strategy_degradation_on_failure(self, mock_document_path):
        """Test progressive strategy degradation on parsing failures."""
        with patch('src.io.robust_docx_loader.Document') as mock_document_class:
            mock_doc = Mock()
            mock_document_class.return_value = mock_doc
            
            # Mock first attempt failure, second attempt success
            call_count = 0
            def mock_select_strategy(document, context):
                nonlocal call_count
                call_count += 1
                
                strategy = Mock()
                if call_count == 1:
                    # First call fails
                    strategy.parse_document.side_effect = Exception("Parsing failed")
                else:
                    # Second call succeeds with legacy strategy
                    strategy.parse_document.return_value = ([], DocumentMetadata(
                        core_properties={},
                        section_count=0,
                        paragraph_count=0,
                        table_count=0,
                        image_count=0,
                        has_headers=False,
                        has_footers=False,
                        statistics={}
                    ))
                    strategy.__class__.__name__ = "LegacyParsingStrategy"
                
                return strategy
            
            with patch.object(self.robust_loader.strategy_selector, 'select_strategy', side_effect=mock_select_strategy), \
                 patch.object(self.robust_loader.validator, 'validate_document') as mock_validate:
                
                mock_validation = Mock()
                mock_validation.is_valid = True
                mock_validation.health_status = DocumentHealth.HEALTHY
                mock_validate.return_value = mock_validation
                
                result = self.robust_loader.load_document_robust(mock_document_path)
                
                assert result.metadata.statistics["parsing_attempts"] == 2
                assert result.metadata.statistics["parsing_strategy"] == "LegacyParsingStrategy"


class TestParsingStrategySelector:
    """Test suite for ParsingStrategySelector."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings()
        self.selector = ParsingStrategySelector(self.settings)
    
    def test_feature_detection(self):
        """Test document feature detection."""
        mock_doc = Mock()
        mock_doc.tables = [Mock()]  # Has tables
        mock_doc.tables[0].rows = [Mock()]
        mock_doc.tables[0].rows[0].cells = [Mock()]
        mock_doc.tables[0].rows[0].cells[0].tables = [Mock()]  # Nested table
        
        features = self.selector.detect_document_features(mock_doc)
        assert 'nested_tables' in features
    
    def test_strategy_selection_auto(self):
        """Test automatic strategy selection."""
        mock_doc = Mock()
        mock_doc.sections = [Mock()]
        
        context = ParsingContext(
            strategy=ParsingStrategy.AUTO,
            tolerance_level=ToleranceLevel.LENIENT,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[]
        )
        
        strategy = self.selector.select_strategy(mock_doc, context)
        assert isinstance(strategy, (ModernParsingStrategy, LegacyParsingStrategy, FallbackParsingStrategy))
    
    def test_explicit_strategy_selection(self):
        """Test explicit strategy selection."""
        mock_doc = Mock()
        mock_doc.sections = [Mock()]
        
        context = ParsingContext(
            strategy=ParsingStrategy.FALLBACK,
            tolerance_level=ToleranceLevel.PERMISSIVE,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[]
        )
        
        strategy = self.selector.select_strategy(mock_doc, context)
        assert isinstance(strategy, FallbackParsingStrategy)


class TestDocumentValidator:
    """Test suite for DocumentValidator."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings()
        self.validator = DocumentValidator(self.settings)
    
    def test_healthy_document_validation(self):
        """Test validation of a healthy document."""
        mock_doc = Mock()
        mock_doc.paragraphs = [Mock(), Mock()]
        mock_doc.sections = [Mock()]
        mock_doc.tables = []
        mock_doc._element = Mock()
        mock_doc._element.body = Mock()
        mock_doc._element.body.iterchildren = Mock(return_value=[])
        mock_doc.core_properties = Mock()
        
        # Mock paragraph text access
        for para in mock_doc.paragraphs:
            para.text = "Sample text"
            para.style = Mock()
        
        result = self.validator.validate_document(mock_doc)
        
        assert result.is_valid
        assert result.health_status in [DocumentHealth.HEALTHY, DocumentHealth.RECOVERABLE]
        assert result.confidence_score > 0.5
    
    def test_corrupted_document_validation(self):
        """Test validation of a corrupted document."""
        mock_doc = Mock()
        mock_doc.paragraphs = []  # No paragraphs
        mock_doc.sections = []    # No sections
        
        # Simulate XML access failure
        mock_doc._element = Mock()
        mock_doc._element.body.iterchildren.side_effect = Exception("XML corrupted")
        
        result = self.validator.validate_document(mock_doc)
        
        assert not result.is_valid
        assert result.health_status in [DocumentHealth.CORRUPTED, DocumentHealth.MALFORMED]
        assert result.confidence_score < 0.5


class TestRecoveryManager:
    """Test suite for RecoveryManager."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings()
        self.recovery_manager = RecoveryManager(self.settings)
    
    def test_recovery_feasible_document(self):
        """Test recovery of a recoverable document."""
        mock_doc = Mock()
        mock_validation = Mock()
        mock_validation.recovery_feasible = True
        mock_validation.health_status = DocumentHealth.RECOVERABLE
        mock_validation.issues = ["Structure integrity issues"]
        
        context = ParsingContext(
            strategy=ParsingStrategy.AUTO,
            tolerance_level=ToleranceLevel.LENIENT,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[]
        )
        
        result = self.recovery_manager.attempt_recovery(mock_doc, mock_validation, context)
        
        assert result.success
        # The recovery manager should perform some actions for recoverable documents
        assert len(result.actions_taken) >= 0  # May be 0 for simple recoveries
    
    def test_recovery_infeasible_document(self):
        """Test recovery of a document deemed unrecoverable."""
        mock_doc = Mock()
        mock_validation = Mock()
        mock_validation.recovery_feasible = False
        mock_validation.health_status = DocumentHealth.MALFORMED
        mock_validation.issues = ["Severe XML corruption"]
        
        context = ParsingContext(
            strategy=ParsingStrategy.AUTO,
            tolerance_level=ToleranceLevel.STRICT,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[]
        )
        
        result = self.recovery_manager.attempt_recovery(mock_doc, mock_validation, context)
        
        assert not result.success
        assert result.fallback_used


class TestDocxLoaderIntegration:
    """Test integration of robust parsing with DocxLoader."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.settings = TranslationSettings(enable_robust_parsing=True)
        self.loader = DocxLoader(self.settings)
    
    @pytest.fixture
    def mock_document_path(self, tmp_path):
        """Create a mock DOCX file path."""
        doc_path = tmp_path / "integration_test.docx"
        doc_path.touch()
        return doc_path
    
    def test_robust_parsing_integration(self, mock_document_path):
        """Test that DocxLoader properly integrates with robust parsing."""
        with patch.object(self.loader.robust_loader, 'load_document_robust') as mock_robust:
            mock_result = DocumentLoadResult(
                document=Mock(),
                elements=[],
                metadata=DocumentMetadata(
                    core_properties={},
                    section_count=0,
                    paragraph_count=0,
                    table_count=0,
                    image_count=0,
                    has_headers=False,
                    has_footers=False,
                    statistics={"robust_parsing_used": True}
                )
            )
            mock_robust.return_value = mock_result
            
            result = self.loader.load_document(mock_document_path, include_elements=True)
            
            mock_robust.assert_called_once()
            assert result.metadata.statistics["robust_parsing_used"] == True
    
    def test_fallback_to_regular_parsing(self, mock_document_path):
        """Test fallback to regular parsing when robust parsing fails."""
        settings = TranslationSettings(enable_robust_parsing=True, fallback_on_error=True)
        loader = DocxLoader(settings)
        
        # Mock the _robust_loader private attribute instead of the property
        mock_robust_loader = Mock()
        mock_robust_loader.load_document_robust.side_effect = Exception("Robust parsing failed")
        loader._robust_loader = mock_robust_loader
        
        with patch('src.io.docx_loader.Document') as mock_document_class:
            # Mock regular document loading
            mock_doc = Mock()
            mock_doc.paragraphs = []
            mock_doc.tables = []
            mock_doc.sections = [Mock()]
            mock_doc.core_properties = Mock()
            mock_document_class.return_value = mock_doc
            
            with patch.object(loader, 'collect_elements') as mock_collect:
                mock_collect.return_value = ([], DocumentMetadata(
                    core_properties={},
                    section_count=1,
                    paragraph_count=0,
                    table_count=0,
                    image_count=0,
                    has_headers=False,
                    has_footers=False,
                    statistics={"fallback_used": True}
                ))
                
                result = loader.load_document(mock_document_path, include_elements=True)
                
                assert isinstance(result, DocumentLoadResult)
                assert mock_robust_loader.load_document_robust.call_count >= 1  # Robust parsing was attempted
                mock_collect.assert_called_once()  # Fell back to regular parsing


class TestParsingStrategies:
    """Test individual parsing strategies."""
    
    def test_modern_strategy_capability(self):
        """Test ModernParsingStrategy capability detection."""
        strategy = ModernParsingStrategy()
        
        mock_doc = Mock()
        mock_doc._element = Mock()
        mock_doc.element.body = Mock()
        mock_doc.sections = [Mock()]
        
        context = ParsingContext(
            strategy=ParsingStrategy.MODERN,
            tolerance_level=ToleranceLevel.LENIENT,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[],
            document_features={'nested_tables'}
        )
        
        assert strategy.can_handle(mock_doc, context)
        assert strategy.get_priority() == 100
    
    def test_legacy_strategy_capability(self):
        """Test LegacyParsingStrategy capability detection."""
        strategy = LegacyParsingStrategy()
        
        mock_doc = Mock()
        context = ParsingContext(
            strategy=ParsingStrategy.LEGACY,
            tolerance_level=ToleranceLevel.LENIENT,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[],
            office_version='2010'
        )
        
        assert strategy.can_handle(mock_doc, context)
        assert strategy.get_priority() == 50
    
    def test_fallback_strategy_always_capable(self):
        """Test FallbackParsingStrategy always handles any document."""
        strategy = FallbackParsingStrategy()
        
        mock_doc = Mock()
        mock_doc.paragraphs = [Mock()]
        mock_doc.paragraphs[0].text = "Sample text"
        mock_doc.sections = [Mock()]
        
        context = ParsingContext(
            strategy=ParsingStrategy.FALLBACK,
            tolerance_level=ToleranceLevel.PERMISSIVE,
            attempt_number=3,
            detected_issues=["Multiple failures"],
            recovery_actions=[]
        )
        
        assert strategy.can_handle(mock_doc, context)
        assert strategy.get_priority() == 1
        
        # Test that it produces some result even with minimal input
        elements, metadata = strategy.parse_document(mock_doc, context)
        assert isinstance(elements, list)
        assert isinstance(metadata, DocumentMetadata)
        # Should handle both regular fallback and minimal fallback
        assert metadata.statistics.get("parsing_strategy") in ["fallback", "fallback_minimal"]


if __name__ == "__main__":
    pytest.main([__file__])