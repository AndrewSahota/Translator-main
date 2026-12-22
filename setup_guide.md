# Translation Project Setup Guide

## Overview
This guide will help you set up the translation project so you can easily configure the API key, model, and input file through a single `.env` file.

## Required Changes

### 1. Create .env Template
Create a `.env` file in the project root with all the configuration options the user needs:

```env
# Translation Project Configuration
# =============================================================================
# REQUIRED SETTINGS - Update these with your values
# =============================================================================

# OpenAI API Key (Required)
OPENAI_API_KEY=your-openai-api-key-here

# Model to use for translation (Optional - defaults to gpt-5.0-translation)
GPT5_MODEL=gpt-4

# Input file path for translation (Optional - can also use --file argument)
INPUT_FILE=path/to/your/input.docx

# Output file path (Optional - defaults to input_translated.docx)
OUTPUT_FILE=path/to/your/output.docx

# =============================================================================
# OPTIONAL SETTINGS - Adjust as needed
# =============================================================================

# Translation quality settings
TRANSLATION_TEMPERATURE=0.2
TRANSLATION_MAX_RETRIES=3
TRANSLATION_RETRY_BACKOFF_SECONDS=1.5

# Performance settings
ENABLE_STREAMING=true
CHUNK_SIZE_MB=10
MAX_MEMORY_MB=500
TOKENS_PER_MINUTE=40000
REQUESTS_PER_MINUTE=500

# Document processing settings
ENABLE_ROBUST_PARSING=true
USE_SAFE_FORMATTING=true
PRESERVE_FONTS=true
PRESERVE_HYPERLINKS=true
```

### 2. Extend Settings Class
Add support for `INPUT_FILE` and `OUTPUT_FILE` environment variables to [`src/config/settings.py`](src/config/settings.py):

```python
# Add these fields to TranslationSettings class
input_file: Optional[str] = Field(default=None, env="INPUT_FILE")
output_file: Optional[str] = Field(default=None, env="OUTPUT_FILE")
```

### 3. Modify Debug Script
Update [`scripts/debug-translation.py`](scripts/debug-translation.py) to:
- Use `INPUT_FILE` from environment if `--file` argument is not provided
- Show the resolved input file path in the debug output

### 4. User Instructions
After setup, users can:
1. Copy the `.env` template
2. Update `OPENAI_API_KEY` with their key
3. Update `GPT5_MODEL` if they want a different model
4. Update `INPUT_FILE` with their document path
5. Run: `python scripts/debug-translation.py`

## Implementation Plan

1. **Create .env template** - Contains all configuration options with comments
2. **Extend TranslationSettings** - Add input_file and output_file fields  
3. **Update debug script** - Use INPUT_FILE from environment as fallback
4. **Test configuration** - Verify everything works together
5. **Document usage** - Clear instructions for the user

## Benefits

- Single file configuration (`.env`)
- No need to remember command-line arguments
- Clear separation of required vs optional settings
- Easy to share configuration between team members
- Environment-specific configurations possible