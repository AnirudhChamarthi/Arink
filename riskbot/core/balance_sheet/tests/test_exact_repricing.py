from __future__ import annotations

import pytest

from riskbot.contract.types import BsAsset
from riskbot.core.balance_sheet import sample_dataset
from riskbot.core.balance_sheet.engine import Scenario, evaluate

from .conftest import tiny_bank


def test_municipal_htm_586bp_exact():
    res = evaluate(sample_dataset(), Scenario(rate_shock_bp=586))
    row = next(r for r in res.assets if r.id == "municipal_htm")
    assert row.dv / row.mv == pytest.approx(-0.4625, abs=5e-4)
    assert not any("municipal_htm" in w for w in res.warnings)


def test_sixty_year_security_does_not_gain_at_500bp():
    a = BsAsset(id="long", kind="afs_securities", book_value=100, market_value=100, coupon_rate=0.03,
                maturity_years=60, repricing_years=60)
    bank = tiny_bank(assets=[x for x in tiny_bank().assets if x.id != "afs"] + [a])
    row = next(r for r in evaluate(bank, Scenario(rate_shock_bp=500)).assets if r.id == "long")
    assert row.dv < 0
    assert row.dv / row.mv < -0.3
