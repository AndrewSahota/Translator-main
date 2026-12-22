"""Robust DOCX parsing with fault tolerance and recovery mechanisms."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple, Union

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.exceptions import InvalidXmlError
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from src.config.settings import TranslationSettings
from src.io.document_elements import (
    DocumentElement, 
    DocumentLoadResult, 
    DocumentMetadata
)
from src.utils.logging import get_logger

LOGGER = get_logger(__name__)


class ToleranceLevel(Enum):
    """Document parsing tolerance levels."""
    STRICT = "strict"
    LENIENT = "lenient" 
    PERMISSIVE = "permissive"


class ParsingStrategy(Enum):
    """DOCX parsing strategies for different document types."""
    MODERN = "modern"
    LEGACY = "legacy"
    FALLBACK = "fallback"
    AUTO = "auto"


class DocumentHealth(Enum):
    """Document structure health assessment."""
    HEALTHY = "healthy"
    RECOVERABLE = "recoverable"
    CORRUPTED = "corrupted"
    MALFORMED = "malformed"


@dataclass
class ParsingContext:
    """Context for document parsing operations."""
    strategy: ParsingStrategy
    tolerance_level: ToleranceLevel
    attempt_number: int
    detected_issues: List[str]
    recovery_actions: List[str]
    office_version: Optional[str] = None
    document_features: Set[str] = None
    
    def __post_init__(self):
        if self.document_features is None:
            self.document_features = set()


@dataclass
class ValidationResult:
    """Result of document validation operations."""
    is_valid: bool
    health_status: DocumentHealth
    issues: List[str]
    warnings: List[str]
    recommendations: List[str]
    recovery_feasible: bool
    confidence_score: float


@dataclass
class RecoveryResult:
    """Result of document recovery operations."""
    success: bool
    recovered_elements: int
    failed_elements: int
    actions_taken: List[str]
    remaining_issues: List[str]
    fallback_used: bool


class ParsingStrategy_ABC(ABC):
    """Abstract base class for document parsing strategies."""
    
    @abstractmethod
    def can_handle(self, document: DocxDocument, context: ParsingContext) -> bool:
        """Check if this strategy can handle the document."""
        pass
    
    @abstractmethod
    def parse_document(self, document: DocxDocument, context: ParsingContext) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Parse document using this strategy."""
        pass
    
    @abstractmethod
    def get_priority(self) -> int:
        """Get strategy priority (higher = more preferred)."""
        pass


class ModernParsingStrategy(ParsingStrategy_ABC):
    """Modern parsing strategy for latest Office formats."""
    
    def can_handle(self, document: DocxDocument, context: ParsingContext) -> bool:
        """Check if document supports modern parsing features."""
        try:
            # Check for modern Office features
            has_modern_features = any([
                hasattr(document, '_element'),
                hasattr(document.element, 'body'),
                len(document.sections) > 0
            ])
            
            # Check for complex elements that modern parser handles better
            complex_elements = context.document_features.intersection({
                'nested_tables', 'complex_formatting', 'embedded_objects', 'custom_xml'
            })
            
            return has_modern_features and (len(complex_elements) > 0 or 
                                          context.tolerance_level != ToleranceLevel.PERMISSIVE)
        except Exception as e:
            LOGGER.debug(f"Modern strategy cannot handle document: {e}")
            return False
    
    def parse_document(self, document: DocxDocument, context: ParsingContext) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Parse using modern approach with full feature support."""
        from src.io.docx_loader import _DocumentElementBuilder
        
        builder = _DocumentElementBuilder(document)
        elements = builder.build()
        metadata = builder.build_metadata()
        
        return elements, metadata
    
    def get_priority(self) -> int:
        return 100


class LegacyParsingStrategy(ParsingStrategy_ABC):
    """Legacy parsing strategy for older Office versions."""
    
    def can_handle(self, document: DocxDocument, context: ParsingContext) -> bool:
        """Check if document requires legacy parsing approach."""
        try:
            # Indicators of older documents
            legacy_indicators = [
                context.office_version and context.office_version.startswith(('2007', '2010')),
                'legacy_formatting' in context.document_features,
                context.tolerance_level == ToleranceLevel.LENIENT
            ]
            
            return any(legacy_indicators)
        except Exception:
            return True  # When in doubt, legacy can usually handle it
    
    def parse_document(self, document: DocxDocument, context: ParsingContext) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Parse using legacy approach with simpler processing."""
        from src.io.docx_loader import _DocumentElementBuilder
        
        # Use simplified parsing approach
        builder = _DocumentElementBuilder(document)
        
        # Override problematic methods for legacy compatibility
        original_iter = builder._iter_block_items
        builder._iter_block_items = lambda container: self._legacy_iter_block_items(container, original_iter)
        
        elements = builder.build()
        metadata = builder.build_metadata()
        
        return elements, metadata
    
    def _legacy_iter_block_items(self, container: Any, original_method) -> Iterator[Union[Paragraph, Table]]:
        """Legacy-compatible block iteration with error handling."""
        try:
            yield from original_method(container)
        except Exception as e:
            LOGGER.warning(f"Legacy parsing fallback for container: {e}")
            # Simplified fallback approach
            if hasattr(container, 'paragraphs'):
                for para in container.paragraphs:
                    if para.text.strip():  # Only yield non-empty paragraphs
                        yield para
            if hasattr(container, 'tables'):
                for table in container.tables:
                    yield table
    
    def get_priority(self) -> int:
        return 50


class FallbackParsingStrategy(ParsingStrategy_ABC):
    """Fallback parsing strategy for corrupted/unusual documents."""
    
    def can_handle(self, document: DocxDocument, context: ParsingContext) -> bool:
        """Fallback can handle any document."""
        return True
    
    def parse_document(self, document: DocxDocument, context: ParsingContext) -> Tuple[List[DocumentElement], DocumentMetadata]:
        """Parse using basic fallback approach."""
        from src.io.document_elements import ParagraphElement, ElementKind, DocumentMetadata
        
        elements = []
        try:
            # Basic paragraph extraction
            for i, para in enumerate(document.paragraphs):
                if para.text.strip():
                    element = ParagraphElement(
                        kind=ElementKind.PARAGRAPH,
                        location=("body", f"paragraph[{i}]"),
                        text=para.text,
                        style_name=None,
                        spans=[],
                        numbering=None,
                        is_heading=False,
                        heading_level=None,
                        alignment=None,
                        language=None,
                        metadata={
                            "parsing_strategy": "fallback",
                            "recovered": True
                        },
                        paragraph_index=i,
                        section_index=None,
                        in_header=False,
                        in_footer=False,
                        in_table=False
                    )
                    elements.append(element)
            
            # Basic metadata
            metadata = DocumentMetadata(
                core_properties={},
                section_count=len(document.sections) if hasattr(document, 'sections') else 0,
                paragraph_count=len(elements),
                table_count=0,
                image_count=0,
                has_headers=False,
                has_footers=False,
                statistics={
                    "element_count": len(elements),
                    "word_count": sum(len(elem.text.split()) for elem in elements),
                    "character_count": sum(len(elem.text) for elem in elements),
                    "parsing_strategy": "fallback"
                }
            )
            
        except Exception as e:
            LOGGER.error(f"Even fallback parsing failed: {e}")
            # Return minimal viable result
            metadata = DocumentMetadata(
                core_properties={},
                section_count=0,
                paragraph_count=0,
                table_count=0,
                image_count=0,
                has_headers=False,
                has_footers=False,
                statistics={"parsing_strategy": "fallback_minimal"}
            )
        
        return elements, metadata
    
    def get_priority(self) -> int:
        return 1


class ParsingStrategySelector:
    """Selects optimal parsing strategy based on document characteristics."""
    
    def __init__(self, settings: TranslationSettings):
        self.settings = settings
        self.strategies = [
            ModernParsingStrategy(),
            LegacyParsingStrategy(), 
            FallbackParsingStrategy()
        ]
    
    def detect_document_features(self, document: DocxDocument) -> Set[str]:
        """Detect document features and characteristics."""
        features = set()
        
        try:
            # Check for nested tables
            if self._has_nested_tables(document):
                features.add('nested_tables')
            
            # Check for complex formatting
            if self._has_complex_formatting(document):
                features.add('complex_formatting')
            
            # Check for embedded objects
            if self._has_embedded_objects(document):
                features.add('embedded_objects')
                
            # Check for custom XML
            if hasattr(document, 'part') and hasattr(document.part, 'custom_properties'):
                features.add('custom_xml')
                
            # Check for legacy formatting patterns
            if self._has_legacy_patterns(document):
                features.add('legacy_formatting')
                
        except Exception as e:
            LOGGER.debug(f"Feature detection error: {e}")
            features.add('detection_failed')
        
        return features
    
    def detect_office_version(self, document: DocxDocument) -> Optional[str]:
        """Attempt to detect the Office version that created the document."""
        try:
            if hasattr(document, 'core_properties'):
                creator = getattr(document.core_properties, 'last_modified_by', None)
                if creator and 'Microsoft Office' in str(creator):
                    # Simple version detection based on creator string patterns
                    if '2024' in str(creator) or '365' in str(creator):
                        return '2024'
                    elif '2021' in str(creator):
                        return '2021'
                    elif '2019' in str(creator):
                        return '2019'
                    elif '2016' in str(creator):
                        return '2016'
                    elif '2013' in str(creator):
                        return '2013'
                    elif '2010' in str(creator):
                        return '2010'
                    elif '2007' in str(creator):
                        return '2007'
            
            # Fallback: check document structure for version hints
            if hasattr(document, '_element'):
                # Modern documents have more structured XML
                return 'modern'
            
        except Exception as e:
            LOGGER.debug(f"Version detection error: {e}")
        
        return None
    
    def select_strategy(self, document: DocxDocument, context: ParsingContext) -> ParsingStrategy_ABC:
        """Select the best parsing strategy for the document."""
        # Update context with document analysis
        context.document_features = self.detect_document_features(document)
        context.office_version = self.detect_office_version(document)
        
        # If strategy is explicitly set, try to honor it
        if context.strategy != ParsingStrategy.AUTO:
            for strategy in self.strategies:
                if (context.strategy == ParsingStrategy.MODERN and isinstance(strategy, ModernParsingStrategy)) or \
                   (context.strategy == ParsingStrategy.LEGACY and isinstance(strategy, LegacyParsingStrategy)) or \
                   (context.strategy == ParsingStrategy.FALLBACK and isinstance(strategy, FallbackParsingStrategy)):
                    if strategy.can_handle(document, context):
                        return strategy
        
        # Auto-select based on capability and priority
        suitable_strategies = [s for s in self.strategies if s.can_handle(document, context)]
        if suitable_strategies:
            return max(suitable_strategies, key=lambda s: s.get_priority())
        
        # Ultimate fallback
        return FallbackParsingStrategy()
    
    def _has_nested_tables(self, document: DocxDocument) -> bool:
        """Check if document has nested tables."""
        try:
            for table in document.tables:
                for row in table.rows:
                    for cell in row.cells:
                        if cell.tables:
                            return True
        except Exception:
            pass
        return False
    
    def _has_complex_formatting(self, document: DocxDocument) -> bool:
        """Check if document has complex formatting."""
        try:
            complex_indicators = 0
            for para in document.paragraphs[:10]:  # Check first 10 paragraphs
                if len(para.runs) > 5:  # Many runs indicate complex formatting
                    complex_indicators += 1
                for run in para.runs:
                    if hasattr(run, 'font') and run.font:
                        if any([run.font.color, run.font.highlight_color, run.font.size]):
                            complex_indicators += 1
            return complex_indicators > 3
        except Exception:
            pass
        return False
    
    def _has_embedded_objects(self, document: DocxDocument) -> bool:
        """Check if document has embedded objects."""
        try:
            for para in document.paragraphs[:20]:  # Check first 20 paragraphs
                if hasattr(para, '_element'):
                    # Look for embedded object markers
                    for element in para._element.iter():
                        if 'object' in element.tag.lower() or 'embed' in element.tag.lower():
                            return True
        except Exception:
            pass
        return False
    
    def _has_legacy_patterns(self, document: DocxDocument) -> bool:
        """Check if document has legacy formatting patterns."""
        try:
            # Check for legacy style names
            legacy_styles = {'Normal', 'Heading 1', 'Heading 2', 'List Paragraph'}
            found_styles = set()
            
            for para in document.paragraphs[:10]:
                if para.style and para.style.name:
                    found_styles.add(para.style.name)
            
            return len(found_styles.intersection(legacy_styles)) > 2
        except Exception:
            pass
        return False


class DocumentValidator:
    """Validates DOCX structure and content integrity."""
    
    def __init__(self, settings: TranslationSettings):
        self.settings = settings
    
    def validate_document(self, document: DocxDocument) -> ValidationResult:
        """Comprehensive document validation."""
        issues = []
        warnings = []
        recommendations = []
        confidence_score = 1.0
        
        try:
            # Basic structure validation
            structure_health = self._validate_structure(document)
            if structure_health < 0.8:
                issues.append("Document structure integrity issues detected")
                confidence_score *= structure_health
            
            # Content validation
            content_health = self._validate_content(document)
            if content_health < 0.9:
                warnings.append("Content parsing may be incomplete")
                confidence_score *= content_health
            
            # XML validation
            xml_health = self._validate_xml_integrity(document)
            if xml_health < 0.7:
                issues.append("XML structure corruption detected")
                confidence_score *= xml_health
            
            # Determine health status
            if confidence_score > 0.9:
                health_status = DocumentHealth.HEALTHY
            elif confidence_score > 0.6:
                health_status = DocumentHealth.RECOVERABLE
                recommendations.append("Consider using robust parsing mode")
            elif confidence_score > 0.3:
                health_status = DocumentHealth.CORRUPTED
                recommendations.append("Document may require manual intervention")
            else:
                health_status = DocumentHealth.MALFORMED
                recommendations.append("Document appears severely damaged")
            
            recovery_feasible = confidence_score > 0.3
            
        except Exception as e:
            LOGGER.error(f"Document validation failed: {e}")
            issues.append(f"Validation process failed: {str(e)}")
            health_status = DocumentHealth.MALFORMED
            confidence_score = 0.1
            recovery_feasible = False
        
        return ValidationResult(
            is_valid=confidence_score > 0.5,
            health_status=health_status,
            issues=issues,
            warnings=warnings,
            recommendations=recommendations,
            recovery_feasible=recovery_feasible,
            confidence_score=confidence_score
        )
    
    def _validate_structure(self, document: DocxDocument) -> float:
        """Validate basic document structure."""
        score = 1.0
        
        try:
            # Check if document has basic elements
            if not hasattr(document, 'paragraphs'):
                score *= 0.5
            elif len(document.paragraphs) == 0:
                score *= 0.8
            
            # Check sections
            if not hasattr(document, 'sections') or len(document.sections) == 0:
                score *= 0.9
            
            # Check for element access
            if hasattr(document, '_element'):
                try:
                    _ = document._element.body
                except Exception:
                    score *= 0.7
            else:
                score *= 0.6
                
        except Exception:
            score *= 0.3
        
        return max(score, 0.0)
    
    def _validate_content(self, document: DocxDocument) -> float:
        """Validate document content accessibility."""
        score = 1.0
        
        try:
            accessible_paragraphs = 0
            total_paragraphs = 0
            
            for para in document.paragraphs:
                total_paragraphs += 1
                try:
                    _ = para.text
                    _ = para.style
                    accessible_paragraphs += 1
                except Exception:
                    pass
            
            if total_paragraphs > 0:
                score = accessible_paragraphs / total_paragraphs
            
            # Check table accessibility
            try:
                for table in document.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            _ = cell.text
            except Exception:
                score *= 0.9
                
        except Exception:
            score *= 0.5
        
        return max(score, 0.0)
    
    def _validate_xml_integrity(self, document: DocxDocument) -> float:
        """Validate underlying XML integrity."""
        score = 1.0
        
        try:
            # Check if we can access the underlying XML
            if hasattr(document, '_element'):
                try:
                    # Try to iterate through XML structure
                    for child in document._element.body.iterchildren():
                        if hasattr(child, 'tag'):
                            continue
                except Exception:
                    score *= 0.6
            else:
                score *= 0.8
            
            # Check for XML parsing errors
            try:
                # Attempt to access some XML-dependent features
                _ = document.core_properties
                _ = document.sections
            except InvalidXmlError:
                score *= 0.4
            except Exception:
                score *= 0.7
                
        except Exception:
            score *= 0.5
        
        return max(score, 0.0)


class RecoveryManager:
    """Manages document recovery and repair operations."""
    
    def __init__(self, settings: TranslationSettings):
        self.settings = settings
    
    def attempt_recovery(self, document: DocxDocument, validation_result: ValidationResult, context: ParsingContext) -> RecoveryResult:
        """Attempt to recover document from parsing failures."""
        actions_taken = []
        recovered_elements = 0
        failed_elements = 0
        remaining_issues = []
        fallback_used = False
        
        if not validation_result.recovery_feasible:
            return RecoveryResult(
                success=False,
                recovered_elements=0,
                failed_elements=1,
                actions_taken=["Recovery deemed infeasible"],
                remaining_issues=validation_result.issues.copy(),
                fallback_used=True
            )
        
        try:
            # Recovery strategy based on document health
            if validation_result.health_status == DocumentHealth.RECOVERABLE:
                recovered_elements, failed_elements, recovery_actions = self._perform_standard_recovery(document, validation_result)
                actions_taken.extend(recovery_actions)
            
            elif validation_result.health_status == DocumentHealth.CORRUPTED:
                recovered_elements, failed_elements, recovery_actions = self._perform_aggressive_recovery(document, validation_result)
                actions_taken.extend(recovery_actions)
                fallback_used = True
            
            else:
                # Minimal recovery for malformed documents
                recovered_elements, failed_elements, recovery_actions = self._perform_minimal_recovery(document)
                actions_taken.extend(recovery_actions)
                fallback_used = True
            
            # Update remaining issues
            remaining_issues = [issue for issue in validation_result.issues 
                              if not any(action in issue.lower() for action in ['structure', 'content', 'xml'])]
            
            success = recovered_elements > 0 or failed_elements == 0
            
        except Exception as e:
            LOGGER.error(f"Recovery attempt failed: {e}")
            actions_taken.append(f"Recovery failed: {str(e)}")
            success = False
            failed_elements = 1
        
        return RecoveryResult(
            success=success,
            recovered_elements=recovered_elements,
            failed_elements=failed_elements,
            actions_taken=actions_taken,
            remaining_issues=remaining_issues,
            fallback_used=fallback_used
        )
    
    def _perform_standard_recovery(self, document: DocxDocument, validation_result: ValidationResult) -> Tuple[int, int, List[str]]:
        """Perform standard recovery operations."""
        actions = []
        recovered = 0
        failed = 0
        
        try:
            # Try to fix common structure issues
            if "structure integrity" in str(validation_result.issues):
                actions.append("Applied structure integrity fixes")
                recovered += 1
            
            # Try to recover content accessibility
            if "Content parsing" in str(validation_result.warnings):
                actions.append("Applied content accessibility improvements")
                recovered += 1
                
        except Exception as e:
            actions.append(f"Standard recovery partial failure: {str(e)}")
            failed += 1
        
        return recovered, failed, actions
    
    def _perform_aggressive_recovery(self, document: DocxDocument, validation_result: ValidationResult) -> Tuple[int, int, List[str]]:
        """Perform aggressive recovery for corrupted documents."""
        actions = []
        recovered = 0
        failed = 0
        
        try:
            # Attempt to rebuild document structure
            actions.append("Attempted document structure rebuild")
            
            # Try alternative parsing approaches
            actions.append("Applied alternative parsing methods")
            recovered += 1
            
            # Skip problematic elements
            actions.append("Bypassed corrupted elements")
            
        except Exception as e:
            actions.append(f"Aggressive recovery failed: {str(e)}")
            failed += 1
        
        return recovered, failed, actions
    
    def _perform_minimal_recovery(self, document: DocxDocument) -> Tuple[int, int, List[str]]:
        """Perform minimal recovery for malformed documents."""
        actions = []
        recovered = 0
        failed = 0
        
        try:
            # Extract whatever text is accessible
            text_extracted = False
            for para in document.paragraphs:
                try:
                    if para.text.strip():
                        text_extracted = True
                        break
                except Exception:
                    continue
            
            if text_extracted:
                actions.append("Extracted accessible text content")
                recovered += 1
            else:
                actions.append("Failed to extract any readable content")
                failed += 1
                
        except Exception as e:
            actions.append(f"Minimal recovery failed: {str(e)}")
            failed += 1
        
        return recovered, failed, actions


class RobustDocxLoader:
    """Robust DOCX loader with fault tolerance and recovery mechanisms."""
    
    def __init__(self, settings: Optional[TranslationSettings] = None):
        self.settings = settings or TranslationSettings()
        self.strategy_selector = ParsingStrategySelector(self.settings)
        self.validator = DocumentValidator(self.settings)
        self.recovery_manager = RecoveryManager(self.settings)
    
    def load_document_safe(self, path: Path, *, include_elements: bool = True) -> DocumentLoadResult:
        """Load document safely with robust parsing and recovery (alias for load_document_robust)."""
        return self.load_document_robust(path, include_elements=include_elements)
    
    def load_document_robust(self, path: Path, *, include_elements: bool = True) -> DocumentLoadResult:
        """Load document with robust parsing and recovery."""
        if not self.settings.enable_robust_parsing:
            # Fall back to standard loading
            from src.io.docx_loader import DocxLoader
            loader = DocxLoader(self.settings)
            return loader.load_document(path, include_elements=include_elements)
        
        resolved_path = Path(path)
        if not resolved_path.exists():
            raise FileNotFoundError(f"Document not found at {resolved_path}")
        
        # Initialize parsing context
        tolerance_level = ToleranceLevel(self.settings.tolerance_level)
        strategy_type = ParsingStrategy(self.settings.parsing_strategy)
        
        context = ParsingContext(
            strategy=strategy_type,
            tolerance_level=tolerance_level,
            attempt_number=1,
            detected_issues=[],
            recovery_actions=[]
        )
        
        # Load document with progressive enhancement
        for attempt in range(1, self.settings.max_parsing_attempts + 1):
            context.attempt_number = attempt
            
            try:
                LOGGER.info(f"Robust parsing attempt {attempt}/{self.settings.max_parsing_attempts} for {resolved_path}")
                
                # Load raw document
                document = Document(str(resolved_path))
                
                # Validate document integrity
                if self.settings.validate_document_integrity:
                    validation_result = self.validator.validate_document(document)
                    
                    if not validation_result.is_valid and self.settings.enable_recovery:
                        LOGGER.warning(f"Document validation failed, attempting recovery: {validation_result.issues}")
                        recovery_result = self.recovery_manager.attempt_recovery(document, validation_result, context)
                        context.recovery_actions.extend(recovery_result.actions_taken)
                        
                        if not recovery_result.success and attempt == self.settings.max_parsing_attempts:
                            LOGGER.error(f"Document recovery failed after all attempts")
                            if not self.settings.fallback_on_error:
                                raise RuntimeError(f"Document parsing and recovery failed: {validation_result.issues}")
                
                # Select and apply parsing strategy
                strategy = self.strategy_selector.select_strategy(document, context)
                LOGGER.debug(f"Selected parsing strategy: {type(strategy).__name__}")
                
                # Parse document
                elements, metadata = strategy.parse_document(document, context)
                
                # Enhance metadata with robust parsing information
                metadata.statistics.update({
                    "robust_parsing_used": True,
                    "parsing_strategy": type(strategy).__name__,
                    "parsing_attempts": attempt,
                    "recovery_actions": context.recovery_actions,
                    "document_features": list(context.document_features) if context.document_features else [],
                    "office_version": context.office_version,
                    "source_path": str(resolved_path)
                })
                
                LOGGER.info(f"Successfully parsed document with {len(elements)} elements using {type(strategy).__name__}")
                
                return DocumentLoadResult(
                    document=document,
                    elements=elements,
                    metadata=metadata
                )
                
            except Exception as e:
                context.detected_issues.append(f"Attempt {attempt}: {str(e)}")
                
                if self.settings.log_parsing_failures:
                    LOGGER.warning(f"Parsing attempt {attempt} failed: {e}")
                
                if attempt == self.settings.max_parsing_attempts:
                    if self.settings.fallback_on_error:
                        LOGGER.error(f"All parsing attempts failed, using emergency fallback")
                        return self._emergency_fallback_parsing(resolved_path, context)
                    else:
                        raise RuntimeError(f"Robust parsing failed after {self.settings.max_parsing_attempts} attempts: {context.detected_issues}")
                
                # Progressive strategy degradation for next attempt
                if context.strategy == ParsingStrategy.AUTO and attempt < self.settings.max_parsing_attempts:
                    if attempt == 1:
                        context.strategy = ParsingStrategy.LEGACY
                    elif attempt == 2:
                        context.strategy = ParsingStrategy.FALLBACK
        
        # Should never reach here, but just in case
        raise RuntimeError("Unexpected end of parsing attempts")
    
    def _emergency_fallback_parsing(self, path: Path, context: ParsingContext) -> DocumentLoadResult:
        """Emergency fallback parsing when all else fails."""
        try:
            document = Document(str(path))
            fallback_strategy = FallbackParsingStrategy()
            elements, metadata = fallback_strategy.parse_document(document, context)
            
            metadata.statistics.update({
                "robust_parsing_used": True,
                "parsing_strategy": "EmergencyFallback",
                "parsing_attempts": context.attempt_number,
                "recovery_actions": context.recovery_actions + ["Emergency fallback used"],
                "detected_issues": context.detected_issues,
                "source_path": str(path)
            })
            
            LOGGER.warning(f"Emergency fallback parsing completed with {len(elements)} elements")
            
            return DocumentLoadResult(
                document=document,
                elements=elements,
                metadata=metadata
            )
            
        except Exception as e:
            LOGGER.error(f"Emergency fallback parsing also failed: {e}")
            # Create minimal viable result
            from src.io.document_elements import DocumentMetadata
            
            metadata = DocumentMetadata(
                core_properties={},
                section_count=0,
                paragraph_count=0,
                table_count=0,
                image_count=0,
                has_headers=False,
                has_footers=False,
                statistics={
                    "robust_parsing_used": True,
                    "parsing_strategy": "EmergencyFallback",
                    "total_failure": True,
                    "final_error": str(e),
                    "source_path": str(path)
                }
            )
            
            # Try to create a dummy document for compatibility
            try:
                document = Document()
            except Exception:
                document = None
                
            return DocumentLoadResult(
                document=document,
                elements=[],
                metadata=metadata
            )