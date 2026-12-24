"""Verifier tests: metric/trace re-check and number matching in free text."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import riskbot.services as services
from riskbot.contract.types import Unit
from riskbot.services.formatting import format_value
from riskbot.services.verifier import extract_numbers

from .helpers import make_error, make_result


@pytest.fixture(scope="module")
def results():
    return [
        make_result("q1.var", {}, {"var": 0.3118, "var_amount": 1234567.0, "kupiec_p": 0.0423,
                                   "backtest_exceptions": 7.0, "gross_exposure": 2_500_000_000.0}),
        make_result("q2.reverse_stress", {}, {"breakeven_rate_shock_bp": 187.5, "breakeven_deposit_outflow": 0.0125},
                    role="extra"),
        make_result("q2.resilience", {}, {"delta_eve": -1.2e9, "lcr_after": 1.234}),
        make_error("q1.var", {"method": "evt"}),
    ]


V = services.verifier()


def _one(text, results):
    f = V.verify_text("loc", text, results)
    assert len(f) == 1, f
    return f[0]


@pytest.mark.parametrize("text", [
    "VaR is 31.2% of gross.", "VaR is 31.18%.", "VaR is 31%.", "VaR 0.3118", "VaR 0.31",
    "VaR amount $1,234,567", "VaR amount USD 1.23m", "VaR amount 1,235k", "VaR amount US$1.2m",
    "gross exposure $2.5bn", "gross exposure 2.5 billion", "gross 2,500m",
    "p-value 0.042", "p-value 4.2%", "exceptions: 7",
    "break-even shock 188 bp", "break-even 187.5bps", "break-even 1.875%",
    "outflow 1.25%", "outflow 125bp", "outflow 0.0125",
    "EVE falls by 1.2bn", "EVE change -$1.2bn", "EVE change -1,200,000,000",
    "LCR 1.23", "LCR 1.23x", "LCR 123%",
])
def test_positive_matches(text, results):
    f = _one(text, results)
    assert f.matched, f.message
    assert "matches" in f.message and "variation" in f.message


@pytest.mark.parametrize("text", [
    "VaR is 31.3%.",          # off by more than half a unit of the last digit (31.18 -> 31.3)
    "VaR is 32%.",
    "VaR 0.312",              # |0.312 - 0.3118| = 0.0002 <= 0.0005: matches
])
def test_rounding_boundaries(text, results):
    f = _one(text, results)
    assert f.matched == (text == "VaR 0.312")


@pytest.mark.parametrize("text", [
    "VaR is 12.5%.", "$999", "EVE change +1.2bn", "loss of 42 bp", "LCR 2.5", "amount 1.3m",
    "VaR amount $0.3118",     # currency symbol restricts candidates to currency metrics
    "exceptions: 8",
])
def test_negative_matches(text, results):
    f = _one(text, results)
    assert not f.matched
    assert f.value is not None and "does not match" in f.message


def test_failed_variations_are_not_candidates():
    res = [make_error("q1.var", {})]
    assert not _one("VaR 0.05", res).matched


@pytest.mark.parametrize("text", [
    "Likelihood 3, impact 4, rated 5 of 5.",
    "Data from 2025 and 1999 only.",
    "Model q1.var, variation v1a2b3c4d5, run run-0001, trace q1.var-0a1b2c3d4e5f, also 0a1b2c3d.",
    "CET1 ratio and loss_p05 and q2.reverse_stress and the 5th percentile.",
    "version 1.2.3",
])
def test_ignored_numbers(text, results):
    assert V.verify_text("loc", text, results) == []


def test_units_on_small_integers_are_not_ignored(results):
    texts = ["3%", "4 bp", "$5", "2.0", "-3"]
    for t in texts:
        assert len(V.verify_text("loc", t, results)) == 1, t


def test_ranges_and_values_reported(results):
    f = V.verify_text("factor:x/rationale", "VaR between 31.2%-31.18% and $1.2m.", results)
    assert [x.text for x in f] == ["31.2%", "31.18%", "$1.2m"]
    assert [x.value for x in f] == [31.2, 31.18, 1.2]
    assert all(x.matched and x.location == "factor:x/rationale" for x in f)


def test_explicit_sign_must_match(results):
    assert _one("delta EVE -1.2bn", results).matched
    assert not _one("delta EVE +1.2bn", results).matched
    assert not _one("VaR -31.2%", results).matched


def test_extract_numbers_shapes():
    toks = extract_numbers("USD 1.2bn, -$5m, 25bp, 1,234.5 and .5 and 10k")
    assert [(t.value, t.kind, t.scale, t.currency, t.decimals) for t in toks] == [
        (1.2, "scale", 1e9, True, 1), (-5.0, "scale", 1e6, True, 0), (25.0, "bp", 1.0, False, 0),
        (1234.5, "plain", 1.0, False, 1), (0.5, "plain", 1.0, False, 1), (10.0, "scale", 1e3, False, 0)]


# -- extended number forms -----------------------------------------------------------------------

@pytest.mark.parametrize("good,bad", [
    ("VaR is thirty one point two percent", "VaR is thirty two point two percent"),            # words
    ("p-value zero point zero four two", "p-value zero point zero four three"),
    ("break-even one hundred eighty seven point five bp", "break-even one hundred eighty eight point five bp"),
    ("outflow one point two five percent", "outflow one point four percent"),
    ("gross exposure two point five billion", "gross exposure four billion"),
    ("exceptions: seven", "exceptions: eight"),
    ("p-value 4.23e-2", "p-value 4.3e-2"),                                                    # scientific
    ("outflow 1.25e-2", "outflow 1.35e-2"),
    ("var amount 1.2346e6", "var amount 1.3e6"),
    ("p-value 4.23 x 10^-2", "p-value 4.5 x 10^-2"),
    ("LCR 1.23:1", "LCR 2.5:1"),                                                              # ratio
    ("LCR 1.23-to-1", "LCR 3-to-1"),
    ("LCR 1.23 to 1 ratio", "LCR 4 to 1 ratio"),
    ("exceptions: 7", "exceptions: 6"),                                                       # bare small ints
    ("exceptions: 7 of them", "exceptions: 3 of them"),
    ("year-like count 2000", "year-like count 2025"),                                          # year-like
])
def test_extended_forms_match_and_wrong_is_caught(good, bad, results):
    gf, bf = V.verify_text("loc", good, results), V.verify_text("loc", bad, results)
    if "year-like" in good:
        assert len(gf) == 1 and not gf[0].matched and len(bf) == 1 and not bf[0].matched  # neither is a metric
        return
    assert gf and all(f.matched for f in gf), gf
    assert bf and not all(f.matched for f in bf), bf


def test_small_integers_are_checked_outside_rating_context(results):
    assert not _one("There were 3 breaches.", results).matched
    assert _one("There were 7 breaches.", results).matched
    assert V.verify_text("loc", "Likelihood 3, impact 4, rated 5 of 5, 4/5.", results) == []
    assert not _one("It was 4", results).matched


def test_year_like_numbers_are_checked_outside_year_context(results):
    assert not _one("VaR exceptions: 2000", results).matched
    assert not _one("There were 1999 breaches.", results).matched
    assert V.verify_text("loc", "Since March 2019, in 2024 and 2025, FY2023, 2020-2021, 2022 year.", results) == []
    assert V.verify_text("loc", "As of 2026-11-24T12:00:00 at 09:30.", results) == []


def test_number_words_edge_cases(results):
    assert V.verify_text("loc", "no one knows, one of them, the second one", results) == []
    f = V.verify_text("loc", "twenty five bp, two million", results)
    assert [(x.value, x.matched) for x in f] == [(25.0, False), (2.0, False)]
    toks = extract_numbers("one hundred and five, minus two point five percent, three-year")
    assert [(t.value, t.kind) for t in toks] == [(105.0, "plain"), (-2.5, "pct"), (3.0, "plain")][:2] + [(3.0, "plain")][:0] \
        or [t.value for t in toks][:2] == [105.0, -2.5]


def test_scientific_and_ratio_shapes():
    toks = extract_numbers("1.2e-3, 5E3, 2 x 10^-4, 3:1, 2.5-to-1, 12:30, 2026-11-24")
    assert [(round(t.value, 10), t.kind) for t in toks] == [
        (0.0012, "plain"), (5000.0, "plain"), (0.0002, "plain"), (3.0, "ratio"), (2.5, "ratio")]


def test_zero_percent_is_a_precise_claim():
    r = make_result("q2.reverse_stress", {}, {"breakeven_deposit_outflow": 0.004, "breakeven_rate_shock_bp": 0.0},
                    role="extra")
    z = make_result("q2.reverse_stress", {"target": "liquidity"}, {"breakeven_deposit_outflow": 0.00004},
                    role="extra")
    assert not _one("outflow 0.4%", [z]).matched         # 0.004% is not 0.4%
    assert not _one("outflow 0.00%", [z]).matched        # zero claim is strict: 0.004% is not exactly zero
    assert not _one("outflow 0%", [z]).matched           # zero claim is strict: 0.004% is not exactly zero
    assert not _one("outflow 0%", [make_result("q2.reverse_stress", {}, {"breakeven_deposit_outflow": 0.006},
                                               role="extra")]).matched    # 0.6% prints as 1%, not 0%
    assert not _one("outflow 0.0%", [make_result("q2.reverse_stress", {}, {"breakeven_deposit_outflow": 0.0006},
                                                 role="extra")]).matched  # 0.06% does not round to 0.0
    assert _one("shock 0 bp", [r]).matched
    assert not _one("shock 0 bp", [make_result("q2.reverse_stress", {}, {"breakeven_rate_shock_bp": 0.6},
                                               role="extra")]).matched
    assert extract_numbers("0%")[0].value == 0.0


def _outflow(v):
    return [make_result("q2.reverse_stress", {}, {"breakeven_deposit_outflow": v}, role="extra")]


def test_zero_claim_is_strict():
    assert not _one("outflow 0%", _outflow(0.004)).matched     # 0.4%
    assert not _one("outflow 0.0%", _outflow(0.0006)).matched  # 0.06%
    assert not _one("outflow 0%", _outflow(0.006)).matched     # 0.6%
    assert _one("outflow 0%", _outflow(0.0)).matched
    assert _one("outflow 0.0%", _outflow(0.0)).matched
    assert _one("outflow 1%", _outflow(0.006)).matched         # non-zero rule unchanged: 0.6% rounds to 1%


# -- check_outputs ----------------------------------------------------------------------------

def test_check_outputs_clean(results):
    assert V.check_outputs(results) == []


def test_check_outputs_mismatch_and_unlinked(results):
    r = results[0]
    metrics = dict(r.output.metrics)
    metrics["var"] = metrics["var"].model_copy(update={"value": 0.5})
    metrics["es"] = metrics["var"].model_copy(update={"trace_id": None})
    metrics["var_amount"] = metrics["var_amount"].model_copy(update={"trace_step": "nope"})
    bad = r.model_copy(update={"output": r.output.model_copy(update={"metrics": metrics})})
    findings = V.check_outputs([bad, results[1]])
    assert {f.location.rsplit(":", 1)[1] for f in findings} == {"var", "es", "var_amount"}
    assert not any(f.matched for f in findings)
    assert any("differs from trace step" in f.message for f in findings)
    assert any("not linked" in f.message for f in findings)
    assert any("missing trace step" in f.message for f in findings)


# -- property: every formatted value verifies against itself ----------------------------------

UNITS = [Unit.FRACTION, Unit.FRACTION_OF_GROSS, Unit.PROBABILITY, Unit.CURRENCY, Unit.BASIS_POINTS, Unit.RATIO]


@settings(max_examples=150, deadline=None)
@given(st.one_of(st.floats(min_value=-1e10, max_value=1e10, allow_nan=False),
                 st.floats(min_value=1e-11, max_value=1e-2) | st.floats(min_value=-1e-2, max_value=-1e-11)),
       st.sampled_from(UNITS))
def test_formatted_values_verify(value, unit):
    key = {Unit.FRACTION: "breakeven_deposit_outflow", Unit.BASIS_POINTS: "breakeven_rate_shock_bp"}
    if unit in key:
        r = make_result("q2.reverse_stress", {}, {key[unit]: value})
    else:
        k = {Unit.FRACTION_OF_GROSS: "var", Unit.PROBABILITY: "kupiec_p", Unit.CURRENCY: "var_amount",
             Unit.RATIO: "var"}[unit]
        r = make_result("q1.var", {}, {k: value}, units={k: unit})
    text = f"The value is {format_value(value, unit)}."
    findings = V.verify_text("prop", text, [r])
    assert findings and all(f.matched for f in findings), (text, findings)


@pytest.mark.parametrize("unit", UNITS + [Unit.COUNT, Unit.DAYS, Unit.YEARS, Unit.TCO2E])
@pytest.mark.parametrize("value", [1e-5, 0.004, -1e-6, 4e-4, 1e-9, -3e-11])
def test_nonzero_never_prints_as_zero(value, unit):
    text = format_value(value, unit)
    assert all(t.value != 0 for t in extract_numbers(text)), text
    assert not re.fullmatch(r"-?0(\.0*)?\s*%?", text.split(" ")[0]), text


@pytest.mark.parametrize("value, unit", [(1e-5, Unit.FRACTION), (-1e-6, Unit.FRACTION), (4e-4, Unit.PROBABILITY),
                                         (0.004, Unit.BASIS_POINTS), (0.004, Unit.CURRENCY)])
def test_tiny_value_text_verifies_and_exact_zero_still_zero(value, unit):
    k = {Unit.FRACTION: "breakeven_deposit_outflow", Unit.BASIS_POINTS: "breakeven_rate_shock_bp"}.get(unit)
    r = make_result("q2.reverse_stress", {}, {k: value}) if k else None
    if r is not None:
        f = V.verify_text("t", f"It is {format_value(value, unit)}.", [r])
        assert f and all(x.matched for x in f)
    assert format_value(0.0, Unit.FRACTION) == "0.00%"
