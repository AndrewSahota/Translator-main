"""Tests for translation prompt construction and chunk translation workflow."""

from __future__ import annotations

import pytest

from src.config import TranslationSettings
from src.models.chunk import Chunk, ChunkType
from src.translation import (
    ChunkTranslationService,
    GptTranslator,
    PromptBuilder,
    TranslationError,
)


class StubChunker:
    """Test double that returns a predefined sequence of chunks."""

    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.calls = 0

    def extract_chunks(self, document):
        self.calls += 1
        return list(self._chunks)


class StubTranslator:
    """Test double that records calls and returns a predefined translation mapping."""

    def __init__(self, response_mapping):
        self.response_mapping = dict(response_mapping)
        self.calls = []

    def translate_chunks(self, chunks, glossary=None):
        invocation = {
            "chunks": list(chunks),
            "glossary": glossary,
        }
        self.calls.append(invocation)
        return dict(self.response_mapping)


class FakeMessage:
    """Minimal representation of an OpenAI message."""
    
    def __init__(self, content: str):
        self.content = content


class FakeChoice:
    """Minimal representation of an OpenAI choice."""
    
    def __init__(self, content: str):
        self.message = FakeMessage(content)


class FakeResponse:
    """Minimal representation of an OpenAI Response."""

    def __init__(self, text: str):
        self.choices = [FakeChoice(text)]


class FakeCompletions:
    """Simulates the OpenAI chat completions API."""

    def __init__(self, payloads):
        self._payloads = list(payloads)
        self.calls = []

    def create(self, **kwargs):
        if not self._payloads:
            raise AssertionError("No more fake payloads configured")
        self.calls.append(kwargs)
        text = self._payloads.pop(0)
        return FakeResponse(text)


class FakeChat:
    """Simulates the OpenAI chat API."""
    
    def __init__(self, payloads):
        self.completions = FakeCompletions(payloads)


class FakeOpenAIClient:
    """Container matching the interface used by ``GptTranslator``."""

    def __init__(self, payloads):
        self.chat = FakeChat(payloads)


def build_sample_chunk(chunk_id: str = "body.paragraph[0]", text: str = "Hello 123.") -> Chunk:
    """Factory helper for common chunk instances used in tests."""
    return Chunk(
        id=chunk_id,
        text=text,
        chunk_type=ChunkType.PARAGRAPH,
        location_path=("body", "paragraph[0]"),
        style_name="Normal",
        metadata={"list_level": None, "in_table": False},
    )


def test_prompt_builder_includes_json_instructions_and_glossary():
    chunk = build_sample_chunk()
    glossary = {"Hello": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"}

    prompt = PromptBuilder().build_prompt(chunk, glossary=glossary)

    assert "Respond strictly as JSON" in prompt
    assert chunk.id in prompt
    assert '"Hello" → "ਸਤ ਸ੍ਰੀ ਅਕਾਲ"' in prompt
    assert "Chunk metadata:" in prompt
    assert "Source text:" in prompt


def test_chunk_translation_service_requests_translations_for_each_chunk():
    chunks = [
        build_sample_chunk("body.paragraph[0]", "First paragraph."),
        build_sample_chunk("body.paragraph[1]", "Second paragraph."),
    ]
    expected_translations = {
        chunk.id: f"Translated {index}" for index, chunk in enumerate(chunks, start=1)
    }

    stub_chunker = StubChunker(chunks)
    stub_translator = StubTranslator(expected_translations)
    service = ChunkTranslationService(stub_chunker, stub_translator)

    dummy_document = object()
    result = service.translate_document(dummy_document)

    assert stub_chunker.calls == 1
    assert len(stub_translator.calls) == 1
    assert stub_translator.calls[0]["chunks"] == chunks
    assert result == expected_translations


def test_gpt_translator_raises_translation_error_on_invalid_json():
    chunk = build_sample_chunk()
    fake_client = FakeOpenAIClient(payloads=["not valid json"])
    translator = GptTranslator(
        settings=TranslationSettings(max_retries=1, openai_api_key="fake_key_for_test"),
        prompt_builder=PromptBuilder(),
        client=fake_client,
    )

    with pytest.raises(TranslationError):
        translator.translate_chunks([chunk])


def test_gpt_translator_raises_value_error_when_api_key_is_none():
    """Test that GptTranslator raises ValueError when API key is None."""
    settings = TranslationSettings(openai_api_key=None)
    
    with pytest.raises(ValueError, match="OpenAI API key is required but not provided"):
        GptTranslator(settings=settings)


def test_gpt_translator_raises_value_error_when_api_key_missing_from_settings():
    """Test that GptTranslator raises ValueError when settings has no API key."""
    settings = TranslationSettings()
    settings.openai_api_key = None  # Explicitly set to None
    
    with pytest.raises(ValueError, match="OpenAI API key is required but not provided"):
        GptTranslator(settings=settings)


def test_gpt_translator_accepts_valid_api_key():
    """Test that GptTranslator initializes successfully with a valid API key."""
    settings = TranslationSettings(openai_api_key="valid_test_key")
    fake_client = FakeOpenAIClient(payloads=[])
    
    # This should not raise any exception
    translator = GptTranslator(settings=settings, client=fake_client)
    assert translator is not None


def test_gpt_translator_uses_correct_openai_api_format():
    """Test that GptTranslator uses the correct OpenAI API format for chat.completions.create."""
    chunk = build_sample_chunk()
    valid_json_response = '{"chunk_id": "body.paragraph[0]", "translation": "ਟਰਾਂਸਲੇਸ਼ਨ"}'
    fake_client = FakeOpenAIClient(payloads=[valid_json_response])
    
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key"),
        client=fake_client,
    )
    
    result = translator.translate_chunks([chunk])
    
    # Verify the API call format
    assert len(fake_client.chat.completions.calls) == 1
    call = fake_client.chat.completions.calls[0]
    
    # Check required parameters
    assert "model" in call
    assert "messages" in call
    assert "temperature" in call
    assert "response_format" in call
    
    # Check message format
    assert isinstance(call["messages"], list)
    assert len(call["messages"]) == 1
    assert call["messages"][0]["role"] == "user"
    assert "content" in call["messages"][0]
    
    # Check response format for JSON
    assert call["response_format"]["type"] == "json_object"
    
    # Verify successful translation
    assert chunk.id in result
    assert result[chunk.id] == "ਟਰਾਂਸਲੇਸ਼ਨ"


def test_gpt_translator_handles_malformed_response_structure():
    """Test error handling for malformed OpenAI response structure."""
    chunk = build_sample_chunk()
    
    class MalformedResponse:
        def __init__(self):
            self.choices = []  # Empty choices
    
    class MalformedCompletions:
        def create(self, **kwargs):
            return MalformedResponse()
    
    class MalformedChat:
        def __init__(self):
            self.completions = MalformedCompletions()
    
    class MalformedClient:
        def __init__(self):
            self.chat = MalformedChat()
    
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key", max_retries=1),
        client=MalformedClient(),
    )
    
    with pytest.raises(TranslationError, match="Malformed GPT response structure"):
        translator.translate_chunks([chunk])


def test_gpt_translator_handles_empty_response_content():
    """Test error handling when OpenAI returns empty content."""
    chunk = build_sample_chunk()
    
    class EmptyContentResponse:
        def __init__(self):
            self.choices = [type('Choice', (), {'message': type('Message', (), {'content': None})()})]
    
    class EmptyContentCompletions:
        def create(self, **kwargs):
            return EmptyContentResponse()
    
    class EmptyContentChat:
        def __init__(self):
            self.completions = EmptyContentCompletions()
    
    class EmptyContentClient:
        def __init__(self):
            self.chat = EmptyContentChat()
    
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key", max_retries=1),
        client=EmptyContentClient(),
    )
    
    with pytest.raises(TranslationError, match="GPT response did not contain textual output"):
        translator.translate_chunks([chunk])


def test_gpt_translator_handles_incomplete_json_payload():
    """Test error handling for incomplete JSON payload from GPT."""
    chunk = build_sample_chunk()
    incomplete_json_responses = [
        '{"chunk_id": "body.paragraph[0]"}',  # Missing translation
        '{"translation": "test"}',  # Missing chunk_id
        '{"chunk_id": null, "translation": "test"}',  # Null chunk_id
        '{"chunk_id": "body.paragraph[0]", "translation": null}',  # Null translation
    ]
    
    for incomplete_response in incomplete_json_responses:
        fake_client = FakeOpenAIClient(payloads=[incomplete_response])
        translator = GptTranslator(
            settings=TranslationSettings(openai_api_key="test_key", max_retries=1),
            client=fake_client,
        )
        
        with pytest.raises(TranslationError, match="Incomplete translation payload"):
            translator.translate_chunks([chunk])


def test_gpt_translator_handles_chunk_id_mismatch_gracefully():
    """Test that translator handles chunk ID mismatch gracefully."""
    chunk = build_sample_chunk("body.paragraph[0]")
    mismatched_response = '{"chunk_id": "different.id", "translation": "ਟਰਾਂਸਲੇਸ਼ਨ"}'
    fake_client = FakeOpenAIClient(payloads=[mismatched_response])
    
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key"),
        client=fake_client,
    )
    
    # Should not raise exception, but should log warning and use expected chunk_id
    result = translator.translate_chunks([chunk])
    
    # Should still return translation mapped to the expected chunk_id
    assert chunk.id in result
    assert result[chunk.id] == "ਟਰਾਂਸਲੇਸ਼ਨ"


def test_gpt_translator_retry_behavior_on_transient_errors():
    """Test retry behavior with exponential backoff on transient errors."""
    from unittest.mock import patch
    from src.translation.translator import TransientTranslationError
    
    chunk = build_sample_chunk()
    
    class FailingClient:
        def __init__(self, fail_count):
            self.fail_count = fail_count
            self.call_count = 0
            
        @property
        def chat(self):
            return self
            
        @property
        def completions(self):
            return self
            
        def create(self, **kwargs):
            self.call_count += 1
            if self.call_count <= self.fail_count:
                from openai import APIError
                # Create a simple RuntimeError to simulate API failure
                raise RuntimeError("Temporary API error")
            return FakeResponse('{"chunk_id": "body.paragraph[0]", "translation": "success"}')
    
    # Test successful retry after 2 failures
    failing_client = FailingClient(fail_count=2)
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key", max_retries=3, retry_backoff_seconds=0.1),
        client=failing_client,
    )
    
    with patch('time.sleep') as mock_sleep:
        result = translator.translate_chunks([chunk])

        # Should succeed after retries
        assert chunk.id in result
        assert result[chunk.id] == "success"

        # Verify retry attempts (rate limiter + translator retry logic)
        assert failing_client.call_count == 3
        # The rate limiter architecture may affect sleep call count, so just verify retries happened
        assert mock_sleep.call_count >= 1  # At least one retry attempt was made
        assert mock_sleep.call_count == 2  # Called twice for the two failures
        
        # Check exponential backoff: first call with 0.1, second with 0.2
        mock_sleep.assert_any_call(0.1)
        mock_sleep.assert_any_call(0.2)


def test_gpt_translator_exhausts_retries_and_raises_error():
    """Test that translator raises error after exhausting all retries."""
    from openai import APIError
    
    chunk = build_sample_chunk()
    
    class AlwaysFailingClient:
        def __init__(self):
            self.call_count = 0
            
        @property
        def chat(self):
            return self
            
        @property
        def completions(self):
            return self
            
        def create(self, **kwargs):
            self.call_count += 1
            # Create a simple RuntimeError to simulate API failure
            raise RuntimeError("Persistent API error")
    
    failing_client = AlwaysFailingClient()
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key", max_retries=2, retry_backoff_seconds=0.1),
        client=failing_client,
    )
    
    with pytest.raises(TranslationError, match="Failed to translate chunk .* after 2 attempts"):
        translator.translate_chunks([chunk])
    
    # Should have made max_retries attempts
    assert failing_client.call_count == 2


def test_gpt_translator_skips_non_translatable_chunks():
    """Test that translator correctly skips non-translatable chunks."""
    from src.models.chunk import Chunk, ChunkType
    
    translatable_chunk = build_sample_chunk("body.paragraph[0]", "Hello world")
    
    # Create non-translatable chunk with IMAGE type from creation
    non_translatable_chunk = Chunk(
        id="image.chunk[0]",
        text="",
        chunk_type=ChunkType.IMAGE,  # Set correctly during creation
        location_path=("body", "image[0]"),
        style_name=None,
        metadata={"source_location": "body.image[0]"},
        chunk_id="image.chunk[0]",
        hierarchy_path=("body", "image[0]"),
        sequence_index=0,
    )
    
    valid_response = '{"chunk_id": "body.paragraph[0]", "translation": "ਹੈਲੋ ਸੰਸਾਰ"}'
    fake_client = FakeOpenAIClient(payloads=[valid_response])
    
    translator = GptTranslator(
        settings=TranslationSettings(openai_api_key="test_key"),
        client=fake_client,
    )
    
    result = translator.translate_chunks([translatable_chunk, non_translatable_chunk])
    
    # Only translatable chunk should be in results
    assert len(result) == 1
    assert translatable_chunk.id in result
    assert non_translatable_chunk.id not in result
    
    # Should only make one API call for the translatable chunk
    assert len(fake_client.chat.completions.calls) == 1