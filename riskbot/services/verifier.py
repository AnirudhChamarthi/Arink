"""Number verifier (``ports.NumberVerifier``): every number shown to a reader must come from a trace.

check_outputs
    For every successful variation, every metric must link to an existing trace step whose value equals it
    (``math.isclose``, rel. tol 1e-9, abs. tol 1e-12). One ``matched=False`` finding per problem; a clean
    run returns ``[]``.

verify_text
    1. *Mask identifiers*: tokens that start with a letter or ``_`` and contain a digit, including chains
       joined by ``. - : /`` (``q1.var``, ``v1a2b3c``, ``run-0001``, ``q2.reverse_stress-0a1b2c3d4e5f``,
       ``CET1``, ``loss_p05``) are blanked so their digits are not read as numbers.
    2. *Extract numbers*: optional sign (only when not glued to a preceding word/number, so ``1%-2%`` is a
       range), optional currency (``$``, ``US$``, ``USD``), digits with optional thousands separators and
       decimals, optional unit suffix: ``%``/``percent``/``pp``, ``bp``/``bps``/``basis points``,
       ``k``/``thousand``, ``m``/``mn``/``million``, ``b``/``bn``/``billion``, ``tn``/``trillion``, ``x``.
       A number glued to other letters (``5th``, ``0a1b``) or part of a dotted version is not a number.
    3. *Other forms*: scientific notation (``1.2e-3``, ``1.2 x 10^-3``; tolerance is half a unit of the last
       mantissa digit scaled by the exponent), numbers in words (``two point five percent``, ``twenty five
       bp``, ``three million``; a bare ``one`` is prose and ignored), and ratios (``3:1``, ``3-to-1``,
       ``2.5 to 1 ratio``; matched against ``ratio`` metrics only).  ISO dates and clock times are masked.
    4. *Ignore* only what is plainly not a claim: plain integers 1-5 without unit, currency or decimals in a
       rating context (``likelihood 3``, ``rated 5 of 5``, ``4/5``) and plain integers 1900-2100 without
       separators in a year context (``in 2025``, ``since March 2019``, ``2023 and 1999``, ``FY2024``).  Any
       other small integer or year-like number is verified like every other number.
    5. *Zero claims*: a printed zero (``0%``, ``0 bp``, ``0.0``) is a precise claim.  It matches only a
       candidate that is exactly zero (``abs(value) < 1e-12``, i.e. float noise only), so ``0%`` does not
       match 0.4% or 0.6% and ``0.0%`` does not match 0.06%.
    6. *Candidates*: every metric of every successful variation, in the representations its unit allows:
       fractions/probabilities as raw, x100 for ``%`` and x10,000 for ``bp``; basis points as raw and /100
       for ``%``; ratios as raw (and x100 for ``%``); currency and other absolute units as raw and /1e3,
       /1e6, /1e9, /1e12 for the scale suffixes. A currency symbol restricts candidates to currency metrics.
    7. *Match* if ``|printed - candidate| <= 0.5 x 10^-decimals`` (half a unit of the last printed digit,
       plus a 1e-9 relative epsilon). An explicitly signed number must match the sign; an unsigned one is
       compared by magnitude (prose like "a fall of 1.2bn" describes a negative ``delta_eve``).
    One ``VerifierFinding`` per extracted number: ``value`` is the number as printed (e.g. 31.2 for
    "31.2%"), ``matched`` says whether a candidate was found, ``message`` names the metric or explains.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from riskbot.contract.types import Unit, VariationResult, VerifierFinding

_IDENT = re.compile(r"(?<![\w])[A-Za-z_]\w*(?:[.\-:/]\w+)*")

_NUM = re.compile(
    r"""
    (?P<sign>(?<![\w.%)\]])[-+−])?
    (?P<cur>US\$|\$|USD\s?)?
    (?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)
    (?P<exp>e[-+−]?\d+|\s?(?:×|\*|x)\s?10\s?\^\s?[-+−]?\d+)?
    (?P<suf>
        \s?(?:%|percent\b|pp\b|bps?\b|basis\ points?\b|thousand\b|million\b|mn\b|billion\b|bn\b|trillion\b)
      | (?:k|m|b|tn|x)\b
    )?
    (?![\w])(?!\.\d)(?!,\d{3})
    """,
    re.VERBOSE | re.IGNORECASE,
)

_DATE = re.compile(r"(?<![\w.])\d{4}[-/]\d{2}[-/]\d{2}(?![\d])")
_TIME = re.compile(r"(?<![\d.:,])(?:\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?(?![\d:])"
                   r"|\d{1,2}:\d{2}(?=\s?[ap]m\b))", re.IGNORECASE)
_RATIO = re.compile(
    r"(?<![\w.:,])(?P<a>\d+(?:\.\d+)?)(?:\s?:\s?|-to-)(?P<b>\d+(?:\.\d+)?)(?![\w:]|,\d|\.\d)"
    r"|(?<![\w.:,])(?P<a2>\d+(?:\.\d+)?)\s+to\s+(?P<b2>1(?:\.0+)?)(?=\s+(?:ratio|leverage|coverage)\b)",
    re.IGNORECASE)

_UNITS_W = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_TENS_W = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split())
           if w != "_"}
_NUMWORD = "|".join(sorted([*_UNITS_W, *_TENS_W, "hundred"], key=len, reverse=True))
_WORDS = re.compile(
    rf"\b(?:(?P<neg>minus|negative)\s+)?(?P<run>(?:{_NUMWORD})(?:(?:[\s-]+(?:and\s+)?)(?:{_NUMWORD}))*)\b(?!-[A-Za-z])"
    rf"(?:\s+point(?P<frac>(?:\s+(?:zero|oh|one|two|three|four|five|six|seven|eight|nine))+)\b)?"
    r"(?:\s+(?P<suf>percent|per\s?cent|percentage\ points?|basis\ points?|bps?|thousand|million|billion|trillion)\b)?",
    re.IGNORECASE)

_YEAR_WORDS = (r"in|since|from|until|till|during|before|after|between|fy|fiscal|year|years|dated|as\s+of|through|"
               r"q[1-4]|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
               r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
_YEAR_BEFORE = re.compile(
    rf"(?:\b(?:{_YEAR_WORDS})\.?,?\s*|\b(?:{_YEAR_WORDS})\s+\d{{1,2}},?\s*|\b(?:19|20)\d\d\s*(?:,|and|or|to|-|–|/|&)\s*"
    r"|\bfy\s?)$", re.IGNORECASE)
_YEAR_AFTER = re.compile(r"^\s*(?:(?:year|fy|annual|calendar)\b|(?:-|–|/|to\s)\s*(?:19|20)\d\d\b)", re.IGNORECASE)
_RATING_BEFORE = re.compile(
    r"\b(?:likelihood|impact|rating|rated|score|scored|severity|level|tier|grade|control|residual|inherent)\s*"
    r"(?:of|is|was|=|:|at|as)?\s*$", re.IGNORECASE)
_RATING_BEFORE_5 = re.compile(r"(?:\b(?:out\s+of|of)\s+|/\s*)$", re.IGNORECASE)
_RATING_AFTER = re.compile(r"^\s*(?:/\s*5\b|out\s+of\s+5\b|of\s+5\b)", re.IGNORECASE)

_SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
           "trillion": 1e12, "tn": 1e12}
_FRACTIONS = {Unit.FRACTION, Unit.FRACTION_OF_GROSS, Unit.PROBABILITY}
_ABSOLUTE = {Unit.CURRENCY, Unit.COUNT, Unit.TCO2E, Unit.TCO2E_PER_MUSD, Unit.DAYS, Unit.YEARS}


@dataclass(frozen=True)
class _Token:
    text: str
    value: float  # as printed, signed if a sign was printed
    signed: bool
    decimals: int
    kind: str  # "plain" | "pct" | "bp" | "scale" | "ratio"
    scale: float
    currency: bool
    tol_scale: float = 1.0  # multiplies half a unit of the last printed digit (exponent, ratio denominator)
    start: int = 0


@dataclass(frozen=True)
class _Candidate:
    value: float
    kind: str
    scale: float
    unit: Unit
    label: str  # "q1.var.var = 0.0312 (fraction_of_gross) in variation v..."


def _mask_identifiers(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        return " " * len(tok) if any(c.isdigit() for c in tok) else tok

    return _IDENT.sub(repl, text)


def _blank(masked: str, start: int, end: int) -> str:
    return masked[:start] + " " * (end - start) + masked[end:]


def _kind_of(suf: str) -> tuple[str, float]:
    suf = re.sub(r"\s+", " ", suf.strip().lower())
    if suf in ("%", "percent", "per cent", "pp", "percentage point", "percentage points"):
        return "pct", 1.0
    if suf.startswith("bp") or suf.startswith("basis"):
        return "bp", 1.0
    if suf in _SCALES:
        return "scale", _SCALES[suf]
    return "plain", 1.0


def _parse_words(words: list[str]) -> list[int]:
    """Numbers spelled by a run of number words; grammar breaks start a new number (``two three`` -> 2, 3)."""
    out: list[int] = []
    total = cur = 0
    state = "start"  # start | unit | tens | hundred | after_hundred
    have = False

    def flush() -> None:
        nonlocal total, cur, state, have
        if have:
            out.append(total + cur)
        total = cur = 0
        state, have = "start", False

    for w in words:
        if w == "and":
            if state != "hundred":
                flush()
            continue
        if w == "hundred":
            if state == "start" or (state == "unit" and cur < 10):
                cur = (cur or 1) * 100
            else:
                flush()
                cur = 100
            state, have = "hundred", True
        elif w in _TENS_W:
            if state in ("start", "hundred"):
                cur += _TENS_W[w]
            else:
                flush()
                cur = _TENS_W[w]
            state, have = "tens", True
        else:
            v = _UNITS_W[w]
            if state == "tens" and cur % 10 == 0 and cur % 100 >= 20 and 0 < v < 10:
                cur += v
                state = "unit"
            elif state in ("start", "hundred"):
                cur += v
                state = "unit" if v < 10 else "tens"
                have = True
            else:
                flush()
                cur, state, have = v, "unit" if v < 10 else "tens", True
    flush()
    return out


def _word_tokens(masked: str) -> list[_Token]:
    toks: list[_Token] = []
    for m in _WORDS.finditer(masked):
        words = [w for w in re.split(r"[\s-]+", m.group("run").lower()) if w]
        nums = _parse_words(words)
        if not nums:
            continue
        frac = m.group("frac")
        suf = (m.group("suf") or "").lower()
        # only the last number of a run can carry the fraction and suffix
        # (earlier ones are reported plain; positions are approximated by the whole match)
        for i, n in enumerate(nums):
            last = i == len(nums) - 1
            value, decimals = float(n), 0
            if last and frac:
                digits = [("0" if w == "oh" else str(_UNITS_W[w])) for w in frac.lower().split()]
                value = float(f"{n}." + "".join(digits))
                decimals = len(digits)
            kind, scale = _kind_of(suf) if last and suf else ("plain", 1.0)
            if len(nums) == 1 and n == 1 and not frac and not suf:
                continue  # a bare "one" is prose
            neg = bool(m.group("neg")) and i == 0
            toks.append(_Token(text=m.group(0).strip(), value=-value if neg else value, signed=neg,
                               decimals=decimals, kind=kind, scale=scale, currency=False, start=m.start()))
    return toks


def extract_numbers(text: str) -> list[_Token]:
    """Numbers in ``text`` after masking identifiers, dates and times (see module docstring)."""
    masked = text
    for rx in (_DATE, _TIME):
        masked = rx.sub(lambda m: " " * len(m.group(0)), masked)
    tokens: list[_Token] = []

    for m in _RATIO.finditer(masked):
        a, b = m.group("a") or m.group("a2"), m.group("b") or m.group("b2")
        fb = float(b)
        if fb == 0:
            continue
        dec = len(a.split(".", 1)[1]) if "." in a else 0
        tokens.append(_Token(text=m.group(0).strip(), value=float(a) / fb, signed=False, decimals=dec,
                             kind="ratio", scale=1.0, currency=False, tol_scale=1.0 / fb, start=m.start()))
    for m in _RATIO.finditer(masked):  # blank after scanning so offsets stay valid
        masked = _blank(masked, m.start(), m.end())
    masked = _mask_identifiers(masked)

    wtoks = _word_tokens(masked)
    tokens.extend(wtoks)

    for m in _NUM.finditer(masked):
        start = m.start()
        if start > 0 and (masked[start - 1].isalnum() or masked[start - 1] in "._"):
            continue
        raw_num = m.group("num")
        sign = m.group("sign")
        cur = bool(m.group("cur"))
        suf = (m.group("suf") or "").strip().lower()
        exp_s = m.group("exp")
        decimals = len(raw_num.split(".", 1)[1]) if "." in raw_num else 0
        value = float(raw_num.replace(",", ""))
        exp = 0
        if exp_s:
            exp = int(re.search(r"[-+−]?\d+$", exp_s).group(0).replace("−", "-"))  # type: ignore[union-attr]
            value *= 10.0 ** exp
        if sign in ("-", "−"):
            value = -value
        before, after = masked[max(0, start - 40):start], masked[m.end():m.end() + 20]
        is_plain_int = not sign and not cur and not suf and decimals == 0 and not exp_s
        if is_plain_int and 1 <= value <= 5 and (
                _RATING_BEFORE.search(before) or _RATING_AFTER.match(after)
                or (value == 5 and _RATING_BEFORE_5.search(before))):
            continue  # rating
        if is_plain_int and "," not in raw_num and 1900 <= value <= 2100 and (
                _YEAR_BEFORE.search(before) or _YEAR_AFTER.match(after)):
            continue  # year
        kind, scale = _kind_of(suf) if suf else ("plain", 1.0)
        tokens.append(_Token(text=text[start:m.end()].strip(), value=value, signed=bool(sign), decimals=decimals,
                             kind=kind, scale=scale, currency=cur, tol_scale=10.0 ** exp, start=start))
    tokens.sort(key=lambda t: t.start)
    return tokens


def _candidates(results: list[VariationResult]) -> list[_Candidate]:
    out: list[_Candidate] = []
    for r in results:
        if r.output is None or r.error:
            continue
        for key, m in r.output.metrics.items():
            v, u = m.value, m.unit
            label = f"{r.spec.model_id}.{key} = {v:.6g} ({u.value}) in variation {r.spec.variation_id}"
            if m.trace_id:
                label += f", trace {m.trace_id}"
            out.append(_Candidate(v, "plain", 1.0, u, label))
            if u in _FRACTIONS:
                out.append(_Candidate(v * 100, "pct", 1.0, u, label))
                out.append(_Candidate(v * 1e4, "bp", 1.0, u, label))
            elif u == Unit.BASIS_POINTS:
                out.append(_Candidate(v, "bp", 1.0, u, label))
                out.append(_Candidate(v / 100, "pct", 1.0, u, label))
            elif u == Unit.RATIO:
                out.append(_Candidate(v * 100, "pct", 1.0, u, label))
            elif u in _ABSOLUTE:
                for s in sorted(set(_SCALES.values())):
                    out.append(_Candidate(v / s, "scale", s, u, label))
    return out


def _match(tok: _Token, cands: list[_Candidate]) -> tuple[_Candidate | None, float]:
    half = 0.5 * 10 ** (-tok.decimals) * tok.tol_scale
    zero_claim = tok.value == 0
    # a printed zero is a precise claim: the candidate must be exactly zero (abs < 1e-12, float noise only);
    # ``tol`` is only reported in messages
    tol = half if zero_claim else half + 1e-9 * max(1.0, abs(tok.value))
    best, best_diff = None, math.inf
    for c in cands:
        if tok.kind == "ratio":
            if c.kind != "plain" or c.unit != Unit.RATIO:
                continue
        elif c.kind != tok.kind or (tok.kind == "scale" and c.scale != tok.scale):
            continue
        if tok.currency and c.unit != Unit.CURRENCY:
            continue
        diff = abs(tok.value - c.value) if tok.signed else abs(abs(tok.value) - abs(c.value))
        if zero_claim:
            ok = abs(c.value) < 1e-12
        else:
            ok = diff <= tol
        if ok and diff < best_diff:
            best, best_diff = c, diff
    return best, tol


class TraceNumberVerifier:
    """``NumberVerifier`` implementation; see the module docstring."""

    def check_outputs(self, results: list[VariationResult]) -> list[VerifierFinding]:
        findings: list[VerifierFinding] = []
        for r in results:
            if r.output is None or r.error:
                continue
            steps = {(t.trace_id, s.id): s for t in r.output.traces for s in t.steps}
            for key, m in r.output.metrics.items():
                loc = f"variation:{r.spec.variation_id}/metric:{key}"
                text = f"{key}={m.value!r}"
                if m.trace_id is None or m.trace_step is None:
                    msg = f"metric {key!r} of {r.spec.model_id} is not linked to a trace step"
                elif (m.trace_id, m.trace_step) not in steps:
                    msg = f"metric {key!r} links to missing trace step {m.trace_id}/{m.trace_step}"
                else:
                    sv = steps[(m.trace_id, m.trace_step)].value
                    if sv is not None and math.isclose(sv, m.value, rel_tol=1e-9, abs_tol=1e-12):
                        continue
                    msg = f"metric {key!r}={m.value!r} differs from trace step {m.trace_id}/{m.trace_step} value {sv!r}"
                findings.append(VerifierFinding(location=loc, text=text, value=m.value, matched=False, message=msg))
        return findings

    def verify_text(self, location: str, text: str, results: list[VariationResult]) -> list[VerifierFinding]:
        cands = _candidates(results)
        n_ok = sum(1 for r in results if r.output is not None and not r.error)
        findings: list[VerifierFinding] = []
        for tok in extract_numbers(text):
            best, tol = _match(tok, cands)
            if best is not None:
                msg = f"{tok.text!r} matches {best.label}"
            else:
                how = {"pct": "as a percentage", "bp": "in basis points", "scale": f"scaled by {tok.scale:g}",
                       "plain": "as a plain number", "ratio": "as a ratio"}[tok.kind]
                cur = " (currency metrics only)" if tok.currency else ""
                msg = (f"{tok.text!r} does not match any metric value of the {n_ok} successful variation(s) "
                       f"{how}{cur} within +/-{tol:.2g}; quote numbers from the results only")
            findings.append(VerifierFinding(location=location, text=tok.text, value=tok.value,
                                            matched=best is not None, message=msg))
        return findings
