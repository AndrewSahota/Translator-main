#!/bin/bash

# Development environment setup script for the translator project
# This script automates the setup process described in the developer guide

set -e

echo "🚀 Setting up translator development environment..."

# Check if Python 3.11+ is available
echo "📋 Checking Python version..."
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 is not installed. Please install Python 3.11 or higher."
    exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')
REQUIRED_VERSION="3.11"

if ! python3 -c "import sys; exit(0 if sys.version_info >= (3, 11) else 1)"; then
    echo "❌ Python ${PYTHON_VERSION} found, but Python ${REQUIRED_VERSION}+ is required."
    exit 1
fi

echo "✅ Python ${PYTHON_VERSION} found"

# Check if Poetry is installed, install if not
echo "📋 Checking Poetry installation..."
if ! command -v poetry &> /dev/null; then
    echo "📦 Poetry not found. Installing Poetry..."
    curl -sSL https://install.python-poetry.org | python3 -
    export PATH="$HOME/.local/bin:$PATH"
    
    if ! command -v poetry &> /dev/null; then
        echo "❌ Poetry installation failed. Please install manually: https://python-poetry.org/docs/#installation"
        exit 1
    fi
fi

echo "✅ Poetry found"

# Install project dependencies
echo "📦 Installing project dependencies..."
poetry install

# Install pre-commit hooks
echo "🔧 Setting up pre-commit hooks..."
poetry run pip install pre-commit
poetry run pre-commit install
poetry run pre-commit install --hook-type pre-push

# Create .env file if it doesn't exist
if [ ! -f .env ]; then
    echo "🔧 Creating .env file..."
    cat > .env << 'EOF'
# OpenAI API Configuration
# OPENAI_API_KEY=your-api-key-here

# Development Settings
TRANSLATION_TEMPERATURE=0.2
TRANSLATION_MAX_RETRIES=3
ENABLE_STREAMING=true
LOG_PARSING_FAILURES=true

# Rate Limiting (adjust based on your API tier)
TOKENS_PER_MINUTE=40000
REQUESTS_PER_MINUTE=500

# Memory Management
CHUNK_SIZE_MB=10
MAX_MEMORY_MB=500

# Development/Testing Overrides
# TOLERANCE_LEVEL=lenient
# ENABLE_ROBUST_PARSING=true
# CIRCUIT_BREAKER_ENABLED=true
EOF
    echo "✅ Created .env file - please add your OpenAI API key"
else
    echo "✅ .env file already exists"
fi

# Verify installation by running tests
echo "🧪 Verifying installation by running a quick test..."
if poetry run python -c "from src.config.settings import TranslationSettings; print('✅ Configuration validation passed')"; then
    echo "✅ Installation verification passed"
else
    echo "❌ Installation verification failed"
    exit 1
fi

# Create necessary directories
echo "📁 Creating development directories..."
mkdir -p logs
mkdir -p temp
mkdir -p test-data

echo ""
echo "🎉 Development environment setup complete!"
echo ""
echo "Next steps:"
echo "1. Add your OpenAI API key to the .env file"
echo "2. Activate the virtual environment: poetry shell"
echo "3. Run tests: poetry run pytest"
echo "4. Try the CLI: poetry run translator-cli --help"
echo ""
echo "For more information, see docs/developer_guide.md"