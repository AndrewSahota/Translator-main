#!/bin/bash

# Test runner script for the translator project
# Provides convenient commands for running different types of tests

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Helper functions
print_section() {
    echo -e "\n${BLUE}$1${NC}"
    echo "=================================="
}

print_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠️  $1${NC}"
}

print_error() {
    echo -e "${RED}❌ $1${NC}"
}

# Check if we're in a poetry environment
check_environment() {
    if ! command -v poetry &> /dev/null; then
        print_error "Poetry not found. Please install Poetry first."
        exit 1
    fi
    
    if [ -z "$VIRTUAL_ENV" ] && [ -z "$POETRY_ACTIVE" ]; then
        print_warning "Not in virtual environment. Using 'poetry run' prefix."
        POETRY_RUN="poetry run"
    else
        POETRY_RUN=""
    fi
}

# Run unit tests
run_unit_tests() {
    print_section "Running Unit Tests"
    $POETRY_RUN pytest tests/test_translation_service.py tests/test_docx_chunker.py tests/test_rate_limiting.py -v
}

# Run integration tests
run_integration_tests() {
    print_section "Running Integration Tests"
    $POETRY_RUN pytest tests/test_cli_pipeline.py tests/test_integration_fixes.py -v
}

# Run all tests
run_all_tests() {
    print_section "Running All Tests"
    $POETRY_RUN pytest -v
}

# Run tests with coverage
run_coverage_tests() {
    print_section "Running Tests with Coverage"
    
    if ! $POETRY_RUN python -c "import coverage" &> /dev/null; then
        print_warning "Coverage not installed. Installing..."
        $POETRY_RUN pip install coverage pytest-cov
    fi
    
    $POETRY_RUN pytest --cov=src --cov-report=html --cov-report=term -v
    
    if [ -d "htmlcov" ]; then
        print_success "Coverage report generated in htmlcov/index.html"
    fi
}

# Run performance tests
run_performance_tests() {
    print_section "Running Performance Tests"
    $POETRY_RUN pytest tests/test_token_efficiency.py tests/test_optimized_chunker.py -v --durations=10
}

# Run specific test pattern
run_test_pattern() {
    local pattern=$1
    print_section "Running Tests Matching: $pattern"
    $POETRY_RUN pytest -k "$pattern" -v
}

# Run tests for specific file
run_file_tests() {
    local file=$1
    if [ ! -f "$file" ]; then
        print_error "Test file not found: $file"
        exit 1
    fi
    
    print_section "Running Tests in: $file"
    $POETRY_RUN pytest "$file" -v
}

# Run smoke tests (quick verification)
run_smoke_tests() {
    print_section "Running Smoke Tests"
    
    # Test imports
    print_section "Testing Imports"
    $POETRY_RUN python -c "
from src.config.settings import TranslationSettings
from src.chunking.docx_chunker import DocxChunker
from src.translation.translator import GptTranslator
from src.pipeline.orchestrator import TranslationPipeline
print('✅ All imports successful')
"
    
    # Test configuration
    print_section "Testing Configuration"
    $POETRY_RUN python -c "
from src.config.settings import TranslationSettings
settings = TranslationSettings()
print('✅ Configuration loaded successfully')
"
    
    # Run a few critical tests
    print_section "Running Critical Tests"
    $POETRY_RUN pytest tests/test_translation_service.py::test_gpt_translator_accepts_valid_api_key -v
    $POETRY_RUN pytest tests/test_docx_chunker.py::test_chunker_handles_malformed_document_gracefully -v
}

# Lint code
run_linting() {
    print_section "Running Code Linting"
    
    # Check if tools are installed
    tools_missing=false
    
    if ! $POETRY_RUN python -c "import black" &> /dev/null; then
        print_warning "Black not installed. Installing..."
        $POETRY_RUN pip install black
    fi
    
    if ! $POETRY_RUN python -c "import isort" &> /dev/null; then
        print_warning "isort not installed. Installing..."
        $POETRY_RUN pip install isort
    fi
    
    if ! $POETRY_RUN python -c "import flake8" &> /dev/null; then
        print_warning "flake8 not installed. Installing..."
        $POETRY_RUN pip install flake8
    fi
    
    # Run formatting
    print_section "Code Formatting"
    $POETRY_RUN black src/ tests/ scripts/ --check --diff
    $POETRY_RUN isort src/ tests/ scripts/ --check-only --diff --profile black
    
    # Run linting
    print_section "Code Linting"
    $POETRY_RUN flake8 src/ --max-line-length=88 --extend-ignore=E203,W503,E501
}

# Format code
format_code() {
    print_section "Formatting Code"
    
    $POETRY_RUN pip install black isort
    $POETRY_RUN black src/ tests/ scripts/
    $POETRY_RUN isort src/ tests/ scripts/ --profile black
    
    print_success "Code formatting complete"
}

# Show test statistics
show_test_stats() {
    print_section "Test Statistics"
    
    total_tests=$($POETRY_RUN pytest --collect-only -q | grep "test session starts" -A 1000 | grep -c "^tests/")
    
    echo "Test files:"
    find tests/ -name "test_*.py" | while read -r file; do
        test_count=$($POETRY_RUN pytest "$file" --collect-only -q 2>/dev/null | grep -c "<Function\|<Method" || echo "0")
        echo "  $(basename "$file"): $test_count tests"
    done
    
    echo ""
    echo "Total test files: $(find tests/ -name "test_*.py" | wc -l)"
    echo "Estimated total tests: $total_tests"
}

# Show usage information
show_help() {
    echo "Usage: $0 [COMMAND] [OPTIONS]"
    echo ""
    echo "Commands:"
    echo "  unit           Run unit tests only"
    echo "  integration    Run integration tests only" 
    echo "  all            Run all tests (default)"
    echo "  coverage       Run tests with coverage report"
    echo "  performance    Run performance tests"
    echo "  smoke          Run quick smoke tests"
    echo "  lint           Run code linting"
    echo "  format         Format code with black and isort"
    echo "  stats          Show test statistics"
    echo "  pattern <pat>  Run tests matching pattern"
    echo "  file <file>    Run tests in specific file"
    echo "  help           Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0 unit                                    # Run unit tests"
    echo "  $0 coverage                                # Run with coverage"
    echo "  $0 pattern chunker                         # Run chunker tests"
    echo "  $0 file tests/test_translation_service.py  # Run specific file"
    echo ""
}

# Main execution
main() {
    check_environment
    
    case "${1:-all}" in
        "unit")
            run_unit_tests
            ;;
        "integration")
            run_integration_tests
            ;;
        "all")
            run_all_tests
            ;;
        "coverage")
            run_coverage_tests
            ;;
        "performance")
            run_performance_tests
            ;;
        "smoke")
            run_smoke_tests
            ;;
        "lint")
            run_linting
            ;;
        "format")
            format_code
            ;;
        "stats")
            show_test_stats
            ;;
        "pattern")
            if [ -z "$2" ]; then
                print_error "Pattern required. Usage: $0 pattern <pattern>"
                exit 1
            fi
            run_test_pattern "$2"
            ;;
        "file")
            if [ -z "$2" ]; then
                print_error "File path required. Usage: $0 file <test_file.py>"
                exit 1
            fi
            run_file_tests "$2"
            ;;
        "help"|"-h"|"--help")
            show_help
            ;;
        *)
            print_error "Unknown command: $1"
            show_help
            exit 1
            ;;
    esac
}

# Run main function with all arguments
main "$@"