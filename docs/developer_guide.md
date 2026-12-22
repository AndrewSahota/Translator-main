# Developer Guide

This comprehensive guide will help new developers get up and running with the translator project and understand how to contribute effectively.

## Table of Contents

1. [Development Environment Setup](#development-environment-setup)
2. [Project Structure Guide](#project-structure-guide)
3. [Development Workflow](#development-workflow)
4. [Testing Guide](#testing-guide)
5. [Contribution Guidelines](#contribution-guidelines)
6. [Common Development Tasks](#common-development-tasks)
7. [Troubleshooting](#troubleshooting)

## Development Environment Setup

### Prerequisites

- **Python 3.11 or higher** (required)
- **Poetry 1.5+** (recommended for dependency management)
- **Git** for version control
- **OpenAI API account** with access to GPT models

### System Requirements

- **Operating System**: Windows, macOS, or Linux
- **Memory**: 8GB RAM minimum (16GB recommended for large documents)
- **Storage**: 1GB free space for development environment
- **Network**: Stable internet connection for API calls during development

### Installation Instructions

#### 1. Clone the Repository

```bash
git clone <repository-url>
cd translator
```

#### 2. Set Up Virtual Environment with Poetry (Recommended)

```bash
# Install Poetry if not already installed
curl -sSL https://install.python-poetry.org | python3 -

# Install project dependencies
poetry install

# Activate the virtual environment
poetry shell
```

#### 3. Alternative Setup with pip

```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# On Windows:
.\.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

# Install dependencies
pip install -e .
```

#### 4. Install Development Dependencies

If using pip, manually install development dependencies:

```bash
pip install pytest>=8.3.0
```

### IDE/Editor Setup Recommendations

#### VS Code Extensions

Install these recommended extensions for the best development experience:

```json
{
  "recommendations": [
    "ms-python.python",
    "ms-python.pylint",
    "ms-python.black-formatter",
    "ms-python.isort",
    "ms-toolsai.jupyter",
    "njpwerner.autodocstring",
    "ms-vscode.test-adapter-converter"
  ]
}
```

#### VS Code Settings

Add to your `.vscode/settings.json`:

```json
{
  "python.defaultInterpreterPath": "./.venv/bin/python",
  "python.linting.enabled": true,
  "python.linting.pylintEnabled": true,
  "python.formatting.provider": "black",
  "python.sortImports.args": ["--profile", "black"],
  "files.exclude": {
    "**/__pycache__": true,
    "**/*.pyc": true,
    ".pytest_cache": true
  },
  "python.testing.pytestEnabled": true,
  "python.testing.pytestArgs": [
    "tests"
  ]
}
```

### Environment Configuration

Create a `.env` file in the project root:

```env
# Required for real translation testing
OPENAI_API_KEY=your-openai-api-key-here

# Development settings
TRANSLATION_TEMPERATURE=0.2
TRANSLATION_MAX_RETRIES=3
ENABLE_STREAMING=true
LOG_PARSING_FAILURES=true

# Testing overrides (optional)
TOKENS_PER_MINUTE=1000
REQUESTS_PER_MINUTE=50
```

## Project Structure Guide

### Overview of Codebase Organization

```
translator/
├── pyproject.toml          # Project metadata and dependencies
├── README.md               # User documentation  
├── glossary.example.json # Example translation glossary
├── .env                    # Environment variables (create this)
├── .gitignore             # Git ignore patterns
├── src/                   # Main application code
│   ├── __init__.py
│   ├── cli.py             # Command-line interface
│   ├── chunking/          # Document chunking logic
│   │   ├── docx_chunker.py      # Main DOCX chunking implementation
│   │   └── optimized_chunker.py # Performance-optimized chunker
│   ├── config/            # Configuration management
│   │   ├── __init__.py
│   │   └── settings.py    # Pydantic settings and pipeline factory
│   ├── io/                # Document I/O operations
│   │   ├── docx_loader.py       # Basic document loading
│   │   ├── docx_writer.py       # Document persistence
│   │   ├── robust_docx_loader.py # Error-resilient loading
│   │   ├── safe_docx_writer.py  # Formatting-safe writing
│   │   ├── streaming_docx_loader.py # Memory-efficient streaming
│   │   ├── streaming_errors.py  # Streaming error handling
│   │   └── document_elements.py # Document structure models
│   ├── models/            # Data models
│   │   ├── __init__.py
│   │   └── chunk.py       # Chunk and manifest models
│   ├── pipeline/          # Translation orchestration
│   │   ├── __init__.py
│   │   └── orchestrator.py # Main translation pipeline
│   ├── translation/       # Translation services
│   │   ├── prompt_builder.py    # GPT prompt construction
│   │   ├── rate_limiter.py      # API rate limiting
│   │   └── translator.py       # GPT translation service
│   └── utils/            # Shared utilities
│       ├── __init__.py
│       └── logging.py    # Logging configuration
├── tests/                # Test suite
│   ├── test_cli_pipeline.py
│   ├── test_docx_chunker.py
│   ├── test_rate_limiting.py
│   ├── test_translation_service.py
│   └── [other test files]
└── docs/                 # Documentation
    ├── api_reference.md
    ├── architecture.md
    └── developer_guide.md (this file)
```

### Key Directories and Their Purposes

#### [`src/chunking/`](../src/chunking/)
- **Purpose**: Document segmentation logic
- **Key Files**:
  - [`docx_chunker.py`](../src/chunking/docx_chunker.py:18) - Main chunking implementation with [`extract_chunks()`](../src/chunking/docx_chunker.py:18)
  - [`optimized_chunker.py`](../src/chunking/optimized_chunker.py) - Performance-optimized version

#### [`src/io/`](../src/io/)
- **Purpose**: Document loading, streaming, and persistence
- **Key Files**:
  - [`docx_loader.py`](../src/io/docx_loader.py:14) - Basic document loading with [`load_document()`](../src/io/docx_loader.py:14)
  - [`streaming_docx_loader.py`](../src/io/streaming_docx_loader.py:353) - Memory streaming with [`should_use_streaming()`](../src/io/streaming_docx_loader.py:353)
  - [`safe_docx_writer.py`](../src/io/safe_docx_writer.py:409) - Formatting preservation with [`apply_chunk_translation_safe()`](../src/io/safe_docx_writer.py:409)

#### [`src/translation/`](../src/translation/)
- **Purpose**: Translation services and API integration
- **Key Files**:
  - [`translator.py`](../src/translation/translator.py:62) - Main translation service with [`translate_chunks()`](../src/translation/translator.py:62)
  - [`rate_limiter.py`](../src/translation/rate_limiter.py:344) - API rate limiting with [`RateLimitManager`](../src/translation/rate_limiter.py:344)

#### [`src/config/`](../src/config/)
- **Purpose**: Configuration management and dependency injection
- **Key Files**:
  - [`settings.py`](../src/config/settings.py:14) - Settings model with [`TranslationSettings`](../src/config/settings.py:14)

### Important Files Developers Should Know About

- **[`pyproject.toml`](../pyproject.toml)** - Project metadata, dependencies, and build configuration
- **[`src/cli.py`](../src/cli.py)** - Command-line interface and argument parsing
- **[`src/config/settings.py`](../src/config/settings.py)** - All configuration options and environment variables
- **[`src/pipeline/orchestrator.py`](../src/pipeline/orchestrator.py:45)** - Main pipeline coordination with [`run()`](../src/pipeline/orchestrator.py:45)
- **[`src/models/chunk.py`](../src/models/chunk.py)** - Core data models for document chunks

### Testing Directory Structure

```
tests/
├── test_cli_pipeline.py         # CLI integration tests
├── test_docx_chunker.py         # Document chunking tests
├── test_rate_limiting.py        # Rate limiting integration tests  
├── test_translation_service.py  # Translation service unit tests
├── test_robust_docx_parsing.py  # Error handling tests
├── test_streaming_docx_loader.py # Memory streaming tests
├── test_safe_docx_writer.py     # Formatting preservation tests
├── test_integration_fixes.py    # Integration test fixes
└── test_[component].py          # Additional component tests
```

## Development Workflow

### Git Workflow and Branching Strategy

#### Branch Naming Convention
- `feature/description-of-feature` - New features
- `bugfix/description-of-fix` - Bug fixes
- `refactor/description-of-refactor` - Code refactoring
- `docs/description-of-change` - Documentation updates

#### Standard Git Flow
```bash
# Create feature branch
git checkout -b feature/new-translation-feature

# Make changes and commit
git add .
git commit -m "feat: add new translation feature

- Implement feature X
- Add tests for feature X  
- Update documentation"

# Push and create pull request
git push origin feature/new-translation-feature
```

### Code Style Guidelines and Linting Setup

#### Code Formatting
The project follows Python community standards:

- **Line length**: 88 characters (Black default)
- **Import sorting**: isort with Black profile
- **String quotes**: Double quotes preferred
- **Type hints**: Required for all public APIs

#### Linting Configuration
Set up linting in your development environment:

```bash
# Install development tools
pip install black isort pylint

# Format code
black src/ tests/

# Sort imports  
isort src/ tests/ --profile black

# Run linting
pylint src/
```

#### Pre-commit Setup (Manual)
Until automated pre-commit hooks are configured:

```bash
# Before committing, run:
black src/ tests/
isort src/ tests/ --profile black
pylint src/
pytest tests/
```

### Running Tests

#### Full Test Suite
```bash
# Using Poetry
poetry run pytest

# Using pip
python -m pytest
```

#### Specific Test Categories
```bash
# Unit tests only
pytest tests/test_translation_service.py

# Integration tests
pytest tests/test_cli_pipeline.py

# With verbose output
pytest -v

# With coverage reporting
pytest --cov=src

# Run tests matching pattern
pytest -k "test_chunker"
```

### Debugging Techniques and Tools

#### Debug Logging
Enable detailed logging during development:

```bash
# Set environment variable
export PYTHON_LOGGING_LEVEL=DEBUG

# Or use CLI flag
poetry run translator-cli --input document.docx --log-level DEBUG
```

#### Common Debug Commands
```bash
# Test rate limiting behavior
TOKENS_PER_MINUTE=100 poetry run translator-cli --input test.docx --log-level DEBUG

# Test streaming with small chunks
CHUNK_SIZE_MB=1 ENABLE_STREAMING=true poetry run translator-cli --input large.docx --log-level DEBUG

# Test robust parsing
ENABLE_ROBUST_PARSING=true TOLERANCE_LEVEL=permissive poetry run translator-cli --input corrupted.docx --log-level DEBUG
```

#### Python Debugger
```python
# Add breakpoint in code
import pdb; pdb.set_trace()

# Or use built-in breakpoint() in Python 3.7+
breakpoint()
```

## Testing Guide

### How to Run the Test Suite

#### Basic Test Execution
```bash
# Run all tests
poetry run pytest

# Run with verbose output
poetry run pytest -v

# Run specific test file
poetry run pytest tests/test_translation_service.py

# Run specific test method
poetry run pytest tests/test_translation_service.py::test_gpt_translator_raises_translation_error_on_invalid_json
```

#### Test Categories
```bash
# Unit tests (fast, no external dependencies)
pytest tests/test_models/ tests/test_chunking/

# Integration tests (slower, may use real APIs in CI)
pytest tests/test_cli_pipeline.py tests/test_pipeline_errors.py

# End-to-end tests
pytest tests/test_integration_fixes.py
```

### Writing New Tests

#### Unit Test Structure
Follow the existing patterns in the test suite:

```python
def test_component_specific_behavior():
    """Test docstring describing what is being tested."""
    # Arrange - Set up test data
    chunk = build_sample_chunk("test.id", "Test text")
    
    # Act - Execute the behavior being tested
    result = translator.translate_chunks([chunk])
    
    # Assert - Verify expected outcomes
    assert chunk.id in result
    assert result[chunk.id] == "Expected translation"
```

#### Integration Test Patterns
```python
def test_end_to_end_workflow(tmp_path: Path) -> None:
    """Test complete workflow with realistic data."""
    # Create test document
    source_doc = Document()
    source_doc.add_paragraph("Test content")
    input_path = tmp_path / "source.docx"
    source_doc.save(input_path)

    # Execute pipeline
    pipeline = build_translation_pipeline()
    output_path = pipeline.run(input_path)

    # Verify results
    assert output_path.exists()
    translated_doc = Document(str(output_path))
    assert translated_doc.paragraphs[0].text != "Test content"
```

#### Test Doubles and Mocking
Use the established patterns for test doubles:

```python
class StubTranslator:
    """Test double for translator component."""
    
    def __init__(self, response_mapping):
        self.response_mapping = response_mapping
        self.calls = []

    def translate_chunks(self, chunks, glossary=None):
        self.calls.append({"chunks": chunks, "glossary": glossary})
        return self.response_mapping
```

### Test Coverage Requirements

#### Minimum Coverage Expectations
- **New code**: 90% line coverage minimum
- **Critical paths**: 100% coverage (translation, I/O operations)
- **Error handling**: All error paths must be tested

#### Running Coverage Analysis
```bash
# Install coverage tools
pip install coverage pytest-cov

# Run tests with coverage
pytest --cov=src --cov-report=html

# View coverage report
open htmlcov/index.html
```

### Mock Data and Fixtures Usage

#### Using Existing Fixtures
The test suite provides several reusable fixtures:

```python
def test_with_temp_directory(tmp_path: Path):
    """tmp_path fixture provides temporary directory."""
    test_file = tmp_path / "test.txt"
    test_file.write_text("content")
    assert test_file.exists()

def test_document_creation():
    """Create test documents with docx library."""
    doc = Document()
    doc.add_paragraph("Test paragraph")
    # Use doc in tests
```

#### Creating Custom Test Data
```python
def build_sample_chunk(chunk_id: str = "body.paragraph[0]", text: str = "Hello 123.") -> Chunk:
    """Factory helper for creating test chunks."""
    return Chunk(
        id=chunk_id,
        text=text,
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name="Normal",
        metadata={"list_level": None, "in_table": False},
    )
```

### Performance Testing Guidelines

#### Benchmarking Translation Speed
```python
import time

def test_translation_performance():
    """Verify translation meets performance requirements."""
    chunks = [build_sample_chunk(f"chunk_{i}") for i in range(100)]
    
    start_time = time.time()
    result = translator.translate_chunks(chunks)
    elapsed_time = time.time() - start_time
    
    # Should process 100 chunks in under 30 seconds
    assert elapsed_time < 30.0
    assert len(result) == 100
```

#### Memory Usage Testing
```python
import psutil
import os

def test_memory_usage_streaming():
    """Verify streaming keeps memory usage reasonable."""
    process = psutil.Process(os.getpid())
    initial_memory = process.memory_info().rss

    # Process large document with streaming
    pipeline.run(large_document_path)
    
    final_memory = process.memory_info().rss
    memory_increase = final_memory - initial_memory
    
    # Should not use more than 100MB additional memory
    assert memory_increase < 100 * 1024 * 1024
```

## Contribution Guidelines

### How to Report Bugs and Request Features

#### Bug Reports
Create issues with this template:

```markdown
## Bug Description
Clear description of the bug

## Steps to Reproduce
1. Step one
2. Step two
3. Expected vs actual behavior

## Environment
- Python version:
- Operating System:
- Project version/commit:

## Additional Context
- Log output (if applicable)
- Sample documents (if shareable)
```

#### Feature Requests
```markdown
## Feature Description
Description of the proposed feature

## Use Case
Why is this feature needed?

## Proposed Implementation
How could this be implemented?

## Alternatives Considered
What other approaches were considered?
```

### Code Review Process

#### Pull Request Requirements
- [ ] All tests pass locally
- [ ] Code follows style guidelines  
- [ ] New code has appropriate test coverage
- [ ] Documentation updated for public API changes
- [ ] Commit messages follow conventional commit format

#### Review Criteria
- **Functionality**: Does the code work as intended?
- **Testing**: Are there appropriate tests?
- **Documentation**: Is the code self-documenting with clear docstrings?
- **Performance**: Are there performance implications?
- **Security**: Are there security considerations?

### Pull Request Guidelines

#### PR Title Format
Use conventional commit format:
- `feat: add new translation feature`
- `fix: resolve memory leak in streaming`
- `docs: update developer guide`
- `refactor: improve chunking performance`

#### PR Description Template
```markdown
## Summary
Brief description of changes

## Type of Change
- [ ] Bug fix
- [ ] New feature  
- [ ] Breaking change
- [ ] Documentation update

## Testing
- [ ] Unit tests added/updated
- [ ] Integration tests added/updated
- [ ] Manual testing performed

## Checklist
- [ ] Code follows style guidelines
- [ ] Self-review completed
- [ ] Documentation updated
- [ ] Tests pass locally
```

### Documentation Updates Requirements

#### When Documentation Updates Are Required
- New public APIs or configuration options
- Changes to CLI interface or arguments
- New features or capabilities
- Changes to installation or setup procedures
- Breaking changes

#### Documentation Standards
- Use clear, concise language
- Provide working code examples
- Include troubleshooting for common issues
- Link to relevant source code using: [`ComponentName`](relative/file/path.ext:line)

### Breaking Changes Protocol

#### Definition of Breaking Changes
- Changes to public API signatures
- Removal of CLI arguments or options
- Changes to configuration file formats
- Changes to output file formats
- Minimum Python version increases

#### Breaking Change Process
1. **Discussion**: Create issue to discuss the breaking change
2. **Documentation**: Clearly document the change and migration path
3. **Deprecation**: If possible, deprecate old behavior first
4. **Migration Guide**: Provide clear migration instructions
5. **Version Bump**: Follow semantic versioning

## Common Development Tasks

### Adding New Translation Features

#### 1. Extend the Prompt Builder
Add new prompt templates or modify existing ones:

```python
# In src/translation/prompt_builder.py
class PromptBuilder:
    def build_prompt(self, chunk: Chunk, glossary=None, new_feature=None):
        # Add your new feature logic here
        prompt_parts = [
            self._base_instructions(),
            self._feature_instructions(new_feature),
            self._chunk_context(chunk),
            self._glossary_section(glossary),
        ]
        return "\n\n".join(prompt_parts)

    def _feature_instructions(self, feature):
        """Add instructions for new feature."""
        if not feature:
            return ""
        return f"Additional instruction: {feature}"
```

#### 2. Update Translation Settings
Add configuration options in [`settings.py`](../src/config/settings.py:14):

```python
class TranslationSettings(BaseSettings):
    # Add new configuration option
    new_feature_enabled: bool = Field(default=False, env="NEW_FEATURE_ENABLED")
    new_feature_param: str = Field(default="default_value", env="NEW_FEATURE_PARAM")
```

#### 3. Add Tests
Create comprehensive tests for the new feature:

```python
def test_new_translation_feature():
    """Test new translation feature behavior."""
    settings = TranslationSettings(new_feature_enabled=True)
    translator = GptTranslator(settings=settings)
    
    chunk = build_sample_chunk()
    result = translator.translate_chunks([chunk])
    
    assert chunk.id in result
    # Add specific assertions for new feature behavior
```

### Extending Chunking Strategies

#### 1. Create New Chunker Class
```python
# In src/chunking/new_chunker.py
from src.chunking.docx_chunker import DocxChunker

class NewChunker(DocxChunker):
    """Custom chunker with specialized behavior."""
    
    def extract_chunks(self, document: Document) -> List[Chunk]:
        """Override base chunking logic."""
        chunks = super().extract_chunks(document)
        return self._apply_custom_processing(chunks)
    
    def _apply_custom_processing(self, chunks: List[Chunk]) -> List[Chunk]:
        """Apply custom processing logic."""
        # Your custom chunking logic here
        return chunks
```

#### 2. Register New Chunker
Update the pipeline factory to support the new chunker:

```python
# In src/config/settings.py
def build_translation_pipeline(settings=None, chunker_type="default"):
    if chunker_type == "custom":
        from src.chunking.new_chunker import NewChunker
        chunker = NewChunker()
    else:
        chunker = DocxChunker()
    
    # Rest of pipeline setup
```

### Adding New I/O Formats

#### 1. Create Format-Specific Loader
```python
# In src/io/new_format_loader.py
from pathlib import Path
from typing import Any

class NewFormatLoader:
    """Loader for new document format."""
    
    def can_load(self, file_path: Path) -> bool:
        """Check if this loader can handle the file."""
        return file_path.suffix.lower() in ['.newformat']
    
    def load_document(self, file_path: Path) -> Any:
        """Load document in new format."""
        # Implementation for new format
        pass
```

#### 2. Update Format Registry
```python
# In src/io/__init__.py
from src.io.docx_loader import DocxLoader
from src.io.new_format_loader import NewFormatLoader

LOADERS = [
    DocxLoader(),
    NewFormatLoader(),
]

def get_loader_for_file(file_path: Path):
    """Get appropriate loader for file."""
    for loader in LOADERS:
        if loader.can_load(file_path):
            return loader
    raise ValueError(f"No loader found for {file_path}")
```

### Performance Optimization Techniques

#### 1. Profiling Code Performance
```bash
# Install profiling tools
pip install cProfile line_profiler memory_profiler

# Profile a specific function
python -m cProfile -s cumulative -m src.cli --input test.docx

# Line-by-line profiling
kernprof -l -v slow_function.py

# Memory profiling
mprof run python -m src.cli --input large_document.docx
mprof plot
```

#### 2. Optimizing Chunking Performance
```python
# Use generators for memory efficiency
def extract_chunks_streaming(self, document):
    """Generator version for memory efficiency."""
    for paragraph in document.paragraphs:
        chunk = self._create_chunk(paragraph)
        if self._should_include_chunk(chunk):
            yield chunk

# Batch processing for API efficiency
def translate_chunks_batched(self, chunks, batch_size=10):
    """Process chunks in batches."""
    results = {}
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i+batch_size]
        batch_results = self._translate_batch(batch)
        results.update(batch_results)
    return results
```

#### 3. Memory Optimization
```python
# Use __slots__ for memory efficiency in data classes
@dataclass
class OptimizedChunk:
    __slots__ = ['id', 'text', 'chunk_type']
    id: str
    text: str
    chunk_type: ChunkType

# Clear references for garbage collection
def process_large_document(self, document):
    chunks = self.extract_chunks(document)
    results = self.translate_chunks(chunks)
    
    # Clear intermediate data
    del chunks
    gc.collect()
    
    return results
```

### Debugging Common Issues

#### Rate Limiting Problems
```python
# Debug rate limiting issues
def debug_rate_limits():
    translator = GptTranslator(settings=settings)
    stats = translator.get_rate_limit_stats()
    
    print(f"Tokens used: {stats.tokens_used}")
    print(f"Requests made: {stats.requests_made}")  
    print(f"Queue size: {stats.queue_size}")
    print(f"Circuit breaker: {stats.circuit_breaker_state}")
```

#### Memory Issues Investigation
```python
import psutil
import gc

def debug_memory_usage():
    """Debug memory usage patterns."""
    process = psutil.Process()
    
    print(f"Memory before: {process.memory_info().rss / 1024 / 1024:.2f} MB")
    
    # Your code here
    result = process_document()
    
    print(f"Memory after: {process.memory_info().rss / 1024 / 1024:.2f} MB")
    print(f"Objects in memory: {len(gc.get_objects())}")
    
    return result
```

## Troubleshooting

### Common Setup Issues

#### Poetry Installation Problems
```bash
# If Poetry installation fails
curl -sSL https://install.python-poetry.org | python3 -

# Add Poetry to PATH (add to ~/.bashrc or ~/.zshrc)
export PATH="$HOME/.local/bin:$PATH"

# Verify installation
poetry --version
```

#### Python Version Conflicts
```bash
# Check Python version
python --version

# If wrong version, use pyenv to manage versions
pyenv install 3.11.0
pyenv local 3.11.0

# Or specify Python version for Poetry
poetry env use python3.11
```

#### Dependency Installation Errors
```bash
# Clear Poetry cache
poetry cache clear pypi --all

# Reinstall dependencies
poetry install --no-cache

# For pip installations
pip install --no-cache-dir -e .
```

### Development Environment Issues

#### Import Errors
```bash
# Ensure you're in the virtual environment
poetry shell
# or
source .venv/bin/activate

# Verify Python path
python -c "import sys; print(sys.path)"

# Install project in editable mode
pip install -e .
```

#### Test Discovery Problems
```bash
# Run pytest with verbose output
pytest -v --collect-only

# Check Python path in tests
python -m pytest tests/ -v

# Ensure __init__.py files exist in test directories
find tests/ -name "*.py" -exec dirname {} \; | sort -u | xargs -I {} touch {}/__init__.py
```

### Runtime Issues

#### OpenAI API Errors
```bash
# Verify API key is set
echo $OPENAI_API_KEY

# Test API connection
python -c "
import openai
client = openai.OpenAI()
try:
    response = client.models.list()
    print('API connection successful')
except Exception as e:
    print(f'API error: {e}')
"
```

#### Memory Errors with Large Documents
```bash
# Enable streaming mode
export ENABLE_STREAMING=true
export CHUNK_SIZE_MB=5
export MAX_MEMORY_MB=1000

# Run with memory monitoring
python -c "
import psutil, os
print(f'Available memory: {psutil.virtual_memory().available / 1024 / 1024:.0f} MB')
"

# Use smaller chunk sizes for very large documents
CHUNK_SIZE_MB=2 poetry run translator-cli --input large_document.docx
```

#### Rate Limiting Issues
```bash
# Check current rate limits
python -c "
from src.config.settings import TranslationSettings
settings = TranslationSettings()
print(f'Tokens per minute: {settings.tokens_per_minute}')
print(f'Requests per minute: {settings.requests_per_minute}')
"

# Adjust rate limits for your API tier
export TOKENS_PER_MINUTE=10000
export REQUESTS_PER_MINUTE=100

# Enable circuit breaker for stability
export CIRCUIT_BREAKER_ENABLED=true
```

### Debugging Commands

#### Comprehensive Debug Session
```bash
# Enable all debugging options
export DEBUG=true
export PYTHON_LOGGING_LEVEL=DEBUG
export LOG_PARSING_FAILURES=true
export VALIDATE_DOCUMENT_INTEGRITY=true

# Run with maximum verbosity
poetry run translator-cli \
  --input problem_document.docx \
  --log-level DEBUG \
  --output debug_output.docx
```

#### Component-Specific Debugging
```bash
# Debug chunking issues
python -c "
from src.chunking.docx_chunker import DocxChunker
from docx import Document

doc = Document('problem.docx')
chunker = DocxChunker()
chunks = chunker.extract_chunks(doc)
print(f'Found {len(chunks)} chunks')
for chunk in chunks[:5]:  # First 5 chunks
    print(f'{chunk.id}: {chunk.text[:50]}...')
"

# Debug translation issues  
python -c "
from src.translation.translator import GptTranslator
from src.config.settings import TranslationSettings

settings = TranslationSettings(openai_api_key='your-key')
translator = GptTranslator(settings=settings)
print('Translator health:', translator.is_rate_limiter_healthy())
stats = translator.get_rate_limit_stats()
print(f'Rate limit stats: {stats}')
"
```

#### Performance Debugging
```bash
# Profile slow operations
python -m cProfile -o profile_output.prof -m src.cli --input slow_document.docx

# Analyze profile
python -c "
import pstats
p = pstats.Stats('profile_output.prof')
p.sort_stats('cumulative').print_stats(20)
"

# Memory profiling
pip install memory-profiler
python -m memory_profiler src/cli.py --input large_document.docx
```

### Getting Help

#### Community Resources
- **GitHub Issues**: Report bugs and request features
- **Documentation**: Check [`docs/`](../docs/) directory for additional guides
- **Code Examples**: Look at [`tests/`](../tests/) for usage examples

#### Debugging Checklist
1. **Environment**: Verify Python version and dependencies
2. **Configuration**: Check environment variables and `.env` file
3. **Logging**: Enable debug logging for detailed output
4. **Tests**: Run relevant tests to isolate the issue
5. **Documentation**: Check API reference and architecture docs
6. **Community**: Search existing issues before creating new ones

---

This developer guide should help you get started with contributing to the translator project. For additional information, see the [Architecture Guide](architecture.md) and [API Reference](api_reference.md).