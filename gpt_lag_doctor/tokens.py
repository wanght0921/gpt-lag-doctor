"""Rough, dependency-free token estimation for mixed Chinese/English text.

The numbers are approximations (roughly +/-30%) intended for spotting oversized
conversations, not for billing.
"""

from __future__ import annotations

import re

CJK_RE = re.compile(
    "[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff"
    "\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]"
)
WHITESPACE_RE = re.compile(r"\s+")


def estimate_tokens(text: str) -> int:
    """Estimate token count: ~1 token per CJK char, ~4 non-space chars per token otherwise."""
    if not text:
        return 0
    cjk_count = len(CJK_RE.findall(text))
    rest = CJK_RE.sub(" ", text)
    other_chars = len(WHITESPACE_RE.sub("", rest))
    return int(round(cjk_count + other_chars / 4.0))
