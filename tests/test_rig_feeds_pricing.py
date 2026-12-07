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
    # Founder, 7 Dec 2026: 15% import duty and 9% luxury duty, each on the cost price (not
    # stacked), give the ex-VAT total; 15% customs VAT on that; 3.5% freight and clearance on the
    # landed cost; selling = landed x 1.40 x 1.15. EU has no import duty.
    from rigbox.pricing import CUSTOM_NATION
    # US: 100 + 15 + 9 = 124.00; VAT 142.60; freight 147.591; x 1.40 x 1.15 = 237.62151; at R18 = 4277.19
    assert indicative_price("100", price_rule(CUSTOM_NATION["US"]), "18") == Decimal("4277.19")
    assert CUSTOM_NATION["CA"] == CUSTOM_NATION["US"]
    # EU: 100 + 9 = 109.00; VAT 125.35; freight 129.73725; x 1.40 x 1.15 = 208.8769725; at R20 = 4177.54
    assert indicative_price("100", price_rule(CUSTOM_NATION["EU"]), "20") == Decimal("4177.54")
    # Landed cost alone (no markup, no selling VAT): 147.591 x 18 = 2656.64
    landed = {**CUSTOM_NATION["US"], "markup_percent": 0, "selling_vat_percent": 0}
    assert indicative_price("100", landed, "18") == Decimal("2656.64")
    with pytest.raises(ValueError):
        price_rule({**CUSTOM_NATION["US"], "vat_percent": "-1"})
    with pytest.raises(ValueError):
        indicative_price("100", price_rule(CUSTOM_NATION["US"]), "0")
