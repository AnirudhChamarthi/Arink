"""Unit-aware number formatting shared by the reporter.

Formats are chosen so that ``verifier.verify_text`` recognises them and matches the underlying value
within half a unit of the last printed digit:

| Unit                              | Format            | Example          |
|-----------------------------------|-------------------|------------------|
| fraction, fraction_of_gross       | percent, 2 dp     | ``3.12%``        |
| probability                       | plain, 3 dp       | ``0.042``        |
| bp                                | thousands, 0 dp   | ``125 bp``       |
| currency                          | thousands, 0 dp (2 dp below 1,000) | ``1,234,568`` |
| count                             | thousands, 0 dp   | ``12``           |
| ratio                             | 2 dp              | ``1.35``         |
| tCO2e / tCO2e per USDm            | thousands, 1 dp   | ``12,345.6 tCO2e`` |
| days / years                      | 0 dp / 2 dp       | ``780 days``     |

A non-zero value that would round to a zero string gets extra decimals (``0.0010%``), never ``0.00%``.
"""

from __future__ import annotations

import math
import re

from riskbot.contract.types import Unit


def _fixed(x: float, dp: int) -> str:
    """``x`` with ``dp`` decimals and thousands separators; a non-zero ``x`` never prints as a zero string.

    If rounding to ``dp`` decimals would print zero for a value the verifier does not treat as zero
    (``abs(x) >= 1e-12``), decimals are added until two significant digits show (``0.0010``), so the
    printed text still verifies against the value.
    """
    s = f"{x:,.{dp}f}"
    if x != 0 and abs(x) >= 1e-12 and float(s.replace(",", "")) == 0:
        dp = min(max(dp, 1 - math.floor(math.log10(abs(x))) ), 20)
        s = f"{x:,.{dp}f}"
    return s


def format_value(value: float, unit: Unit) -> str:
    """Human format of ``value`` in ``unit`` (see the module table)."""
    if unit in (Unit.FRACTION, Unit.FRACTION_OF_GROSS):
        return f"{_fixed(value * 100, 2)}%"
    if unit == Unit.PROBABILITY:
        return _fixed(value, 3)
    if unit == Unit.BASIS_POINTS:
        return f"{_fixed(value, 0)} bp"
    if unit == Unit.CURRENCY:
        return _fixed(value, 0 if abs(value) >= 1000 else 2)
    if unit == Unit.COUNT:
        return _fixed(value, 0)
    if unit == Unit.RATIO:
        return _fixed(value, 2)
    if unit == Unit.TCO2E:
        return f"{_fixed(value, 1)} tCO2e"
    if unit == Unit.TCO2E_PER_MUSD:
        return f"{_fixed(value, 1)} tCO2e/USDm"
    if unit == Unit.DAYS:
        return f"{_fixed(value, 0)} days"
    if unit == Unit.YEARS:
        return f"{_fixed(value, 2)} years"
    return f"{value:,.6g}"


def format_difference(value: float, unit: Unit) -> str:
    """Format a difference of two values in ``unit`` (fractions become percentage points)."""
    if unit in (Unit.FRACTION, Unit.FRACTION_OF_GROSS):
        return f"{_fixed(value * 100, 2)} pp"
    return format_value(value, unit)


_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029\u202a-\u202e\u2066-\u2069]")
_SPECIAL = re.compile(r"([\\`*_\[\]()<>#|~!&]|:(?=/))")


def md_text(text: object) -> str:
    """Neutralise user-supplied free text for inline Markdown/HTML.

    Control and bidi characters are dropped, all line breaks collapse to spaces (so text cannot start a new
    heading, list item, quote or approval line), and every Markdown/HTML special character is backslash
    escaped, so the text renders as inert literal text and cannot form emphasis, links, headings or tags.
    A leading list/ordered-list marker is escaped too.
    """
    s = _CTRL.sub("", re.sub(r"\s+", " ", str(text))).strip()
    s = _SPECIAL.sub(r"\\\1", s)
    s = re.sub(r"^([+\-])", r"\\\1", s)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", s)


def md_cell(text: object) -> str:
    """Escape a value for a Markdown table cell (also neutralises Markdown and HTML)."""
    return md_text(text)


def md_code(text: object) -> str:
    """Inline code span for an identifier-like value; backticks, pipes and line breaks cannot break out."""
    s = _CTRL.sub("", re.sub(r"\s+", " ", str(text))).strip()
    return "`" + s.replace("`", "'").replace("|", "/") + "`"
