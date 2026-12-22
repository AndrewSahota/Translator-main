"""Utilities for constructing GPT prompts for chunk translation tasks."""

from __future__ import annotations

import re
from typing import Mapping, Optional

from src.models.chunk import Chunk


class PromptBuilder:
    """Compose prompts that instruct GPT-5 to translate document chunks."""

    system_brief: str = (
        "You are a meticulous professional translator specializing in Christian church "
        "documents, converting English text into Punjabi while preserving theological "
        "accuracy, structure, and formatting cues."
    )

    def build_prompt(
        self,
        chunk: Chunk,
        glossary: Optional[Mapping[str, str]] = None,
    ) -> str:
        """Return a prompt string for translating a single chunk.

        The prompt requests a JSON response with ``chunk_id`` and ``translation`` fields,
        instructs the model to preserve structural markers and numeric tokens, and embeds
        optional glossary hints plus chunk metadata for additional context. Includes
        Christian context instructions based on detected biblical content.

        Args:
            chunk: The extracted chunk to translate.
            glossary: Optional mapping of English phrases to preferred Punjabi
                translations.

        Returns:
            Fully composed prompt string for submission to GPT-5.
        """
        metadata_hint = self._format_metadata_hint(chunk)
        glossary_hint = self._format_glossary(glossary, chunk.text or "")
        
        # Detect biblical content and get appropriate instructions
        has_biblical_content = self._detect_biblical_content(chunk.text or "")
        christian_instructions = self._get_christian_instructions(has_biblical_content)

        prompt_parts = [
            self.system_brief,
            "",
            "Translate the following English text into Punjabi.",
            "Preserve numbers, bullet/outline markers, and any structural annotations.",
            christian_instructions,
            "Respond strictly as JSON with the following schema:",
            '{ "chunk_id": "<original chunk id>", "translation": "<Punjabi text>" }',
            "",
            f"Chunk identifier: {chunk.id}",
            "Chunk metadata:",
            metadata_hint,
            "",
        ]

        if glossary_hint:
            prompt_parts.extend(
                [
                    "Glossary preferences (apply exactly when the phrase occurs):",
                    glossary_hint,
                    "",
                ]
            )

        prompt_parts.extend(
            [
                "Source text:",
                chunk.text or "[EMPTY]",
                "",
                "Return only JSON. Do not include markdown or explanations.",
            ]
        )

        return "\n".join(prompt_parts).strip()

    def _format_metadata_hint(self, chunk: Chunk) -> str:
        """Return a concise summary of chunk metadata for prompt inclusion.

        Only includes fields relevant to translation decisions. Verbose runtime
        attributes (element_kind, in_header, in_footer, etc.) are omitted to
        keep token counts low.
        """
        parts = [f"Type: {chunk.chunk_type.value}"]

        if chunk.style_name and chunk.style_name.lower() not in ("normal", "default", ""):
            parts.append(f"Style: {chunk.style_name}")

        if chunk.location_path:
            parts.append(f"Location: {' > '.join(chunk.location_path)}")

        if chunk.metadata:
            numbering = chunk.metadata.get("numbering")
            if isinstance(numbering, dict) and numbering.get("level") is not None:
                num_fmt = numbering.get("num_format", "")
                level = numbering["level"]
                parts.append(
                    f"List level: {level}" + (f", format: {num_fmt}" if num_fmt else "")
                )

        return "\n".join(f"- {line}" for line in parts)

    def _format_glossary(
        self,
        glossary: Optional[Mapping[str, str]],
        chunk_text: str = "",
    ) -> str:
        """Return formatted glossary lines filtered to terms present in the chunk.

        Filtering cuts per-call token usage dramatically: a 444-term glossary
        adds ~4,000 tokens when unfiltered; after filtering it typically adds 0-30.
        """
        if not glossary:
            return ""

        text_lower = chunk_text.lower()
        lines = [
            f'- "{source}" \u2192 "{target}"'
            for source, target in glossary.items()
            if source.lower() in text_lower
        ]
        return "\n".join(lines)

    def _detect_biblical_content(self, text: str) -> bool:
        """Detect biblical content including verse references and theological terms.
        
        Args:
            text: The text to analyze for biblical content.
            
        Returns:
            True if biblical content is detected, False otherwise.
        """
        if not text:
            return False
        
        # Bible verse reference patterns
        verse_patterns = [
            # Full book name patterns (e.g., "John 3:16", "Matthew 5:3-12")
            r'\b(?:Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|Samuel|Kings|Chronicles|Ezra|Nehemiah|Esther|Job|Psalms|Proverbs|Ecclesiastes|Song|Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|Matthew|Mark|Luke|John|Acts|Romans|Corinthians|Galatians|Ephesians|Philippians|Colossians|Thessalonians|Timothy|Titus|Philemon|Hebrews|James|Peter|Jude|Revelation)\s+\d+:\d+(?:-\d+)?',
            # Abbreviated book names (e.g., "1 Cor 13:4", "Gen 1:1", "Mt 5:14")
            r'\b(?:1|2|3)?\s*(?:Gen|Ex|Lev|Num|Deut|Josh|Judg|1Sam|2Sam|1Kg|2Kg|1Chr|2Chr|Neh|Est|Ps|Prov|Eccl|Song|Isa|Jer|Lam|Ezek|Dan|Hos|Joel|Amos|Obad|Jon|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Mt|Mk|Lk|Jn|Acts|Rom|1Cor|2Cor|Gal|Eph|Phil|Col|1Th|2Th|1Tim|2Tim|Tit|Phlm|Heb|Jas|1Pet|2Pet|1Jn|2Jn|3Jn|Jude|Rev)\.?\s+\d+:\d+(?:-\d+)?',
            # Alternative abbreviations
            r'\b(?:Matt?|Marc?|Lu?k|Joh?n|Cor|Gala?|Ephe?|Phil|Cole?|Thes?|Timo?|Phile?|Hebr?|Pete?|Jude?|Reve?)\s+\d+:\d+(?:-\d+)?'
        ]
        
        # Check for verse references
        for pattern in verse_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return True
        
        # Biblical terms to detect (key theological concepts)
        biblical_terms = {
            'salvation', 'redemption', 'covenant', 'scripture', 'gospel', 'baptism',
            'resurrection', 'crucifixion', 'atonement', 'sanctification', 'justification',
            'messiah', 'christ', 'trinity', 'holy spirit', 'kingdom of god', 'eternal life',
            'born again', 'lamb of god', 'son of god', 'lord jesus', 'savior', 'redeemer',
            'psalm', 'proverbs', 'testament', 'biblical', 'christian', 'disciples', 'apostles',
            'prophet', 'ministry', 'fellowship', 'congregation', 'worship', 'prayer',
            'blessing', 'miracle', 'parable', 'repentance', 'forgiveness', 'sin', 'grace',
            'faith', 'hope', 'love', 'peace', 'joy', 'righteousness', 'holiness'
        }
        
        # Convert text to lowercase for case-insensitive matching
        text_lower = text.lower()
        
        # Check for biblical terms
        for term in biblical_terms:
            if term in text_lower:
                return True
        
        return False

    def _get_christian_instructions(self, has_biblical_content: bool) -> str:
        """Return appropriate Christian context instructions based on content type.
        
        Args:
            has_biblical_content: Whether biblical content was detected in the text.
            
        Returns:
            Detailed biblical instructions for biblical content, or general Christian
            context instructions for regular church content.
        """
        if has_biblical_content:
            return (
                "BIBLICAL CONTENT DETECTED: Maintain absolute theological accuracy. "
                "Preserve all Bible verse references exactly. Use established Punjabi "
                "Christian terminology. Ensure doctrinal consistency with orthodox "
                "Christian theology. Handle sacred names and concepts with reverence."
            )
        else:
            return (
                "Apply Christian context sensitivity. Use appropriate Punjabi Christian terminology."
            )