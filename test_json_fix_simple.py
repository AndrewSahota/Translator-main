#!/usr/bin/env python3
"""
Simple test to validate the JSON parsing error fix.
"""

import json
from unittest.mock import Mock
from src.translation.translator import GptTranslator, TranslationResult
from src.config.settings import TranslationSettings
from src.models.chunk import Chunk, ChunkType

def create_mock_response(content: str):
    """Create a mock OpenAI response with the specified content."""
    mock_response = Mock()
    mock_choice = Mock()
    mock_message = Mock()
    mock_message.content = content
    mock_choice.message = mock_message
    mock_response.choices = [mock_choice]
    return mock_response

def test_json_parsing_fix():
    """Test the JSON parsing fix with the exact error scenario."""
    
    print("Testing JSON Parsing Error Fix")
    print("=" * 40)
    
    # Create translator with test settings
    settings = TranslationSettings()
    settings.openai_api_key = "test-key"
    translator = GptTranslator(settings=settings)
    
    # Test the exact error scenario: unterminated string at char 74
    chunk_id = "body.table[5].row[3].cell[0].paragraph[1]"
    
    # This simulates the exact truncated JSON that was causing the error
    truncated_json = '{"translation": "This is a test translation that gets cut off suddenly'
    
    print(f"Testing with truncated JSON: {repr(truncated_json)}")
    
    try:
        mock_response = create_mock_response(truncated_json)
        result = translator._extract_translation_payload(mock_response, chunk_id)
        
        if result and isinstance(result, TranslationResult):
            print(f"SUCCESS: Recovered translation: {repr(result.translation)}")
            print("Fallback parsing worked!")
            return True
        else:
            print("FAILED: No translation recovered")
            return False
            
    except Exception as exc:
        print(f"FAILED: Got exception: {exc}")
        return False

def test_fallback_strategies():
    """Test individual fallback strategies."""
    
    print("\nTesting Fallback Parsing Strategies")
    print("=" * 40)
    
    translator = GptTranslator()
    
    test_cases = [
        {
            "name": "Add closing quotes and brace",
            "input": '{"translation": "Test translation text',
            "should_work": True
        },
        {
            "name": "Missing closing brace only", 
            "input": '{"translation": "Complete text", "chunk_id": "test"',
            "should_work": True
        },
        {
            "name": "Regex extraction",
            "input": 'prefix {"translation": "Extracted text" incomplete',
            "should_work": True
        },
        {
            "name": "Complete garbage",
            "input": 'This is not JSON at all',
            "should_work": False
        }
    ]
    
    success_count = 0
    
    for case in test_cases:
        print(f"\nTesting: {case['name']}")
        print(f"Input: {repr(case['input'][:50])}")
        
        try:
            result = translator._attempt_fallback_json_parsing(case['input'], "test-chunk")
            
            if result and result.translation:
                print(f"SUCCESS: '{result.translation}'")
                if case['should_work']:
                    success_count += 1
            else:
                print("No recovery")
                if not case['should_work']:
                    success_count += 1
                    
        except Exception as exc:
            print(f"Exception: {exc}")
            if not case['should_work']:
                success_count += 1
    
    print(f"\nFallback Results: {success_count}/{len(test_cases)} correct")
    return success_count == len(test_cases)

def main():
    """Run the tests."""
    
    print("JSON Parsing Fix Validation")
    print("=" * 50)
    
    # Run tests
    test1_passed = test_json_parsing_fix()
    test2_passed = test_fallback_strategies()
    
    print(f"\nFinal Results:")
    print(f"Main JSON Fix Test: {'PASSED' if test1_passed else 'FAILED'}")
    print(f"Fallback Strategies: {'PASSED' if test2_passed else 'FAILED'}")
    
    if test1_passed and test2_passed:
        print(f"\nALL TESTS PASSED!")
        print("The JSON parsing fix should handle the original error:")
        print("- 'json.decoder.JSONDecodeError: Unterminated string starting at: line 1 column 75'")
        print("\nImplemented fixes:")
        print("* Comprehensive logging of raw API responses")
        print("* Multiple fallback parsing strategies")
        print("* Intelligent retry mechanism for JSON errors")
        print("* Graceful degradation with partial recovery")
        return True
    else:
        print(f"\nSome tests failed - review the implementation")
        return False

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)