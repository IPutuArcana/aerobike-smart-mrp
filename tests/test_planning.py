"""Unit tests: SS/ROP/netting, BOM explosion, forecast selection, shortage rule."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pytest

from aerobike.catalog import BOM
from aerobike.exceptions.rules import check_supply_shortage
from aerobike.planning.bom import BomCycleError, components_of, explode, low_level_codes
from aerobike.planning.forecast import (STATUS_HIGH_ERROR, STATUS_OK, add_months, forecast_item,
                                        moving_average_3, naive, score, seasonal_naive)
from aerobike.planning.inventory import (CRITICAL, OK, WARNING, classify, item_params,
                                         net_requirement, safety_stock)
from aerobike.planning.ingest import BomRow


# ---------- inventory ----------
def test_safety_stock_matches_hand_calculation():
    # 1.65 x sqrt(30 x 5^2 + 20^2 x 5^2) = 1.65 x sqrt(10750) = 171.08
    assert safety_stock(20, 5, 30, 5) == pytest.approx(171.08, abs=0.01)


def test_item_params_rop_and_target():
    p = item_params("X", monthly_demand=600, monthly_sigma=30, lead_days=30, sigma_lead=5)
    assert p.d == 20
    assert p.safety_stock == pytest.approx(172.27, abs=0.01)  # 1.65 x sqrt(10900)
    assert p.rop == pytest.approx(600 + 172.27, abs=0.01)
    assert p.target == pytest.approx(p.rop + 600, abs=0.02)


@pytest.mark.parametrize("available,expected", [(800, OK), (772.26, OK), (700, WARNING),
                                                (599, CRITICAL)])
def test_classify_bands(available, expected):
    assert classify(available, d=20, lead_days=30, rop=772.26) == expected


def test_net_requirement_orders_up_to_target_and_respects_moq():
    p = item_params("X", 600, 30, 30, 5)
    assert net_requirement(p, 500, 0, 0).order_qty == math.ceil(p.target - 500)
    assert net_requirement(p, 500, 0, 0, min_qty=1000).order_qty == 1000
    assert net_requirement(p, 900, 0, 0).order_qty == 0          # above ROP: no order


def test_reserved_stock_is_not_available():
    p = item_params("X", 600, 30, 30, 5)
    assert net_requirement(p, 900, 200, 0).available == 700


@pytest.mark.parametrize("args", [(-1, 1, 1, 1), (1, 1, -1, 1)])
def test_negative_inputs_rejected(args):
    with pytest.raises(ValueError):
        safety_stock(*args)
    with pytest.raises(ValueError):
        net_requirement(item_params("X", 600, 30, 30, 5), -5, 0, 0)


# ---------- BOM ----------
def test_explode_multi_level_with_shared_parts():
    out = explode({"AB-CITY": 100, "AB-TRAIL": 50}, {"AB-CITY": 10, "AB-TRAIL": 5}, BOM)
    assert out["BAT-PACK-36V"][0] == 150                    # shared by both bikes
    assert out["LI-CELL-21700"][0] == 6000                  # 40 cells per pack, level 2
    assert out["BAT-PACK-36V"][1] == pytest.approx(math.sqrt(10**2 + 5**2))
    assert out["LI-CELL-21700"][1] == pytest.approx(40 * math.sqrt(125))


def test_low_level_codes_and_components():
    levels = low_level_codes(BOM)
    assert levels["AB-CITY"] == 0 and levels["BAT-PACK-36V"] == 1 and levels["LI-CELL-21700"] == 2
    assert ("LI-CELL-21700", 40.0) in components_of("BAT-PACK-36V", BOM)


def test_bom_cycle_and_bad_qty_detected():
    with pytest.raises(BomCycleError):
        low_level_codes([BomRow("A", "B", 1), BomRow("B", "C", 1), BomRow("C", "B", 1)])
    with pytest.raises(ValueError):
        low_level_codes([BomRow("A", "B", 0)])


# ---------- forecast ----------
def _series(values):
    start = date(2023, 12, 1)
    return [(add_months(start, i), float(v)) for i, v in enumerate(values)]


def test_score_metrics():
    m = score([100, 200], [110, 180])
    assert m.mae == 15 and m.mape == pytest.approx(0.1) and m.rmse == pytest.approx(15.81, abs=0.01)


def test_baselines():
    s = _series(range(1, 25))
    assert naive(s, 2) == [24, 24]
    assert moving_average_3(s, 1) == [23]
    assert seasonal_naive(s, 1) == [13]                     # same month last year


def test_forecast_picks_best_model_and_reports_all_metrics():
    pattern = [50, 60, 90, 110, 130, 140, 135, 120, 100, 80, 70, 60]
    res = forecast_item("X", _series(pattern * 3))
    assert res.model == "seasonal_naive" and res.status == STATUS_OK
    assert res.forecast == pattern[0] and res.month == date(2026, 12, 1)
    assert set(res.metrics) >= {"naive", "moving_average_3", "seasonal_naive"}
    assert res.n_train == 30 and res.n_test == 6


def test_forecast_flags_high_error():
    noisy = [10, 300] * 18
    models = {"naive": naive, "moving_average_3": moving_average_3}
    assert forecast_item("X", _series(noisy), models).status == STATUS_HIGH_ERROR


def test_forecast_skips_unavailable_model_and_needs_history():
    def missing(train, h):
        raise ImportError("prophet not installed")

    res = forecast_item("X", _series([10] * 36), {"prophet": missing, "naive": naive})
    assert res.model == "naive"
    with pytest.raises(ValueError):
        forecast_item("X", _series([10] * 10))
    with pytest.raises(RuntimeError):
        forecast_item("X", _series([10] * 36), {"prophet": missing})


# ---------- Week 10 shortage rule (Brandon's numbers) ----------
AS_OF = datetime(2026, 11, 24, 6, 0)


def _day(n):
    return AS_OF + timedelta(days=n)


def test_rule_before_delay_no_exception():
    c = check_supply_shortage(500, 0, [(300, _day(20))], AS_OF, d=20, lead_days=30, safety_stock=100)
    assert (c.available, c.required, c.shortage, c.severity) == (800, 700, 0, OK)


def test_rule_after_delay_shortage_400_critical():
    c = check_supply_shortage(500, 0, [(300, _day(45))], AS_OF, d=20, lead_days=40, safety_stock=100)
    assert (c.available, c.required, c.shortage, c.severity) == (500, 900, 400, CRITICAL)
    assert c.excluded_incoming == 300


def test_rule_boundary_equal_is_not_exception_and_minus_one_is():
    assert check_supply_shortage(900, 0, [], AS_OF, 20, 40, 100).severity == OK
    c = check_supply_shortage(899, 0, [], AS_OF, 20, 40, 100)
    assert c.severity == WARNING and c.shortage == 1
