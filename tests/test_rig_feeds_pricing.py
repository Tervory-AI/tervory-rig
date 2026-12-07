"""Private price math uses decimal amounts and rejects malformed rules."""

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "rig"))

from rigbox.pricing import indicative_price, price_rule  # noqa: E402


def test_landed_cost_and_gross_margin_are_converted_once():
    rule = price_rule({"freight": "10", "duty_percent": "15", "margin_percent": "20"})
    assert indicative_price("100", rule, "18.50") == Decimal("2925.31")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "1e100", "", None])
def test_invalid_cost_never_produces_a_shopper_price(value):
    with pytest.raises(ValueError):
        indicative_price(value, price_rule({}), "18.50")


def test_missing_rate_and_impossible_margin_are_refused():
    with pytest.raises(ValueError):
        indicative_price("10", price_rule({}), "0")
    with pytest.raises(ValueError):
        price_rule({"margin_percent": "100"})


def test_custom_nation_landed_formula_us_canada_and_eu():
    # Founder, 7 Dec 2026: landed = cost + 15% import duty + 9% luxury duty + 15% VAT, then 3.5%
    # freight and clearance on landed cost; selling = landed x 1.40 x 1.15. EU has no import duty.
    from rigbox.pricing import CUSTOM_NATION
    # US: 100 x 1.39 = 139.00; x 1.035 = 143.865; x 1.40 x 1.15 = 231.62265; at R18 = 4169.21
    assert indicative_price("100", price_rule(CUSTOM_NATION["US"]), "18") == Decimal("4169.21")
    assert CUSTOM_NATION["CA"] == CUSTOM_NATION["US"]
    # EU: 100 x 1.24 = 124.00; x 1.035 = 128.34; x 1.40 x 1.15 = 206.6274; at R20 = 4132.55
    assert indicative_price("100", price_rule(CUSTOM_NATION["EU"]), "20") == Decimal("4132.55")
    # Compounded duties, if confirmed instead: 100 x 1.15 x 1.09 x 1.15 = 144.1525 ...
    compound = price_rule({**CUSTOM_NATION["US"], "duty_basis": "compound"})
    assert indicative_price("100", compound, "18") == Decimal("4323.75")
    # Landed cost alone (no markup, no selling VAT): 143.865 x 18 = 2589.57
    landed = {**CUSTOM_NATION["US"], "markup_percent": 0, "selling_vat_percent": 0}
    assert indicative_price("100", landed, "18") == Decimal("2589.57")
    with pytest.raises(ValueError):
        price_rule({**CUSTOM_NATION["US"], "duty_basis": "guess"})
    with pytest.raises(ValueError):
        indicative_price("100", price_rule(CUSTOM_NATION["US"]), "0")
