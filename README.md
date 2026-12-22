# Translator

A Python CLI that translates long English `.docx` documents into Punjabi using OpenAI models while keeping the original Word formatting intact.

## Why I built this

Copy-pasting a long Word document into a translator destroys fonts, headings, bold/italic spans, hyperlinks, and layout, and hitting an API timeout halfway through a 100-page document means starting over.

I built this pipeline to work directly on the underlying OOXML structure: streaming large documents in chunks, keeping run-level styles and links intact, enforcing a custom glossary so key terms stay consistent, and saving checkpoints so interrupted runs resume cleanly.

## What it does

- **Preserves formatting**: keeps fonts, styles, hyperlinks, and document structure across translated runs instead of flattening everything to plain text.
- **Streams large `.docx` files**: splits big documents into manageable XML chunks so memory stays flat.
- **Custom glossaries**: pass a JSON glossary (see [`glossary.example.json`](glossary.example.json)) to enforce consistent Punjabi translations for domain-specific terms.
- **Rate limiting & checkpoints**: token-bucket rate limiting and resumable checkpoints so long runs recover cleanly from API hiccups.

## Quick start

Requires Python 3.10+ and an OpenAI API key.

```bash
pip install -e ".[dev]"
# or with Poetry: poetry install

export OPENAI_API_KEY="sk-your-key"
translator-cli input.docx output_punjabi.docx --glossary glossary.example.json
```

On Windows, you can also run `translate.bat` (pre-wired to `glossary.example.json`).

## Tests & docs

```bash
pytest
```

For architecture notes and chunking/streaming design details, see `docs/developer_guide.md` and `docs/design/`.
