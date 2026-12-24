"""Neutralise free text before it is placed in Markdown (same behaviour as ``riskbot.services.formatting``).

Components may import only ``riskbot.contract``, so this is a small local copy of ``md_text`` / ``md_code``.
"""

from __future__ import annotations

import re

__all__ = ["md_text", "md_code", "safe_formula", "one_line"]

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f  ‪-‮⁦-⁩]")
_SPECIAL = re.compile(r"([\\`*_\[\]()<>#|~!&]|:(?=/))")


def md_text(text: object) -> str:
    """Inline text that renders literally: no line breaks, control/bidi chars, emphasis, links, tags or headings."""
    s = _CTRL.sub("", re.sub(r"\s+", " ", str(text))).strip()
    s = _SPECIAL.sub(r"\\\1", s)
    s = re.sub(r"^([+\-])", r"\\\1", s)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", s)


def md_code(text: object) -> str:
    """Inline code span; backticks, pipes and line breaks cannot break out."""
    s = _CTRL.sub("", re.sub(r"\s+", " ", str(text))).strip()
    return "`" + s.replace("`", "'").replace("|", "/") + "`"


def safe_formula(text: object) -> str:
    """LaTeX for a display-maths block: control chars dropped and ``$$`` / HTML delimiters made unusable."""
    s = _CTRL.sub("", str(text)).strip()
    return s.replace("$$", "$ $").replace("<", r"\lt ").replace(">", r"\gt ")


def one_line(text: object, limit: int = 500) -> str:
    """Plain single-line text (control chars dropped, line breaks collapsed, quotes/backticks softened, truncated)."""
    s = _CTRL.sub("", re.sub(r"\s+", " ", str(text))).strip().replace("`", "'").replace('"', "'")
    return s if len(s) <= limit else s[: limit - 1] + "…"
