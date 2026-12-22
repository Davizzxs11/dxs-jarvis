"""Plain punctuation for text shown to the user.

The DXS edition never shows middle dots or long dashes as separators.
``plain_separators`` rewrites them in text that comes from elsewhere (the
language model, news feeds, song titles). Code and links are left alone.
"""

from __future__ import annotations

import re

_KEEP = re.compile(r"(```.*?```|`[^`\n]*`|https?://\S+)", re.DOTALL)
_DASH = "\u2014\u2013\u2012\u2015"
_DOT = "\u00b7\u2022\u2219\u22c5\u30fb"


def _rewrite(text: str) -> str:
    text = re.sub(rf"(?<=\d)[ \t]*[{_DASH}][ \t]*(?=\d)", "-", text)              # 10–12
    text = re.sub(rf"(?m)^([ \t]*)[{_DASH}{_DOT}][ \t]+", r"\1- ", text)          # list or speech marker
    text = re.sub(rf"[ \t]*[{_DASH}][ \t]*(?=[.,;:!?)\n]|$)", "", text)           # dash before punctuation
    text = re.sub(rf"(?<=[.,;:!?])[ \t]*[{_DASH}{_DOT}][ \t]*", " ", text)        # dash after punctuation
    text = re.sub(rf"[ \t]*[{_DASH}][ \t]*", ", ", text)
    text = re.sub(rf"[ \t]+[{_DOT}][ \t]+", ", ", text)
    return text


def plain_separators(text: str) -> str:
    """``text`` with middle dots and long dashes turned into ordinary punctuation."""
    if not text or not re.search(rf"[{_DASH}{_DOT}]", text):
        return text
    parts = _KEEP.split(text)
    return "".join(part if i % 2 else _rewrite(part) for i, part in enumerate(parts))
