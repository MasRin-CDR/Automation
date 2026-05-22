from __future__ import annotations

import hashlib
import re


def normalize_text_content(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def content_hash(text: str) -> str:
    normalized = normalize_text_content(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
