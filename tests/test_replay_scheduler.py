"""Static vs dynamic replay (proposal slide 12) and the scheduler loop (event processing)."""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from aerobike import cli, scheduler
from aerobike.data.generator import STATIC_ORDERPOINTS, generate
from aerobike.planning import replay
from tests.conftest import BASELINES

START = date(2025, 12, 1)
INSERT_RUN = ("INSERT INTO plan_run(run_id, as_of, data_snapshot_at, status, params_json, created_at) "
              "VALUES (?, ?, 'x', ?, '{}', 'x')")


@pytest.fixture(scope="module")
def result():
    return replay.compare(generate(42), BASELINES)


# ---------- replay ----------
def test_lead_time_draw_is_the_same_for_both_policies():
    assert replay.lead_time_draw("LI-CELL-21700", date(2026, 3, 4)) == \
        replay.lead_time_draw("LI-CELL-21700", date(2026, 3, 4))


def test_cell_lead_time_draws_reflect_the_disruption():
    before = [replay.lead_time_draw("LI-CELL-21700", date(2026, 3, d)) for d in range(1, 29)]
    after = [replay.lead_time_draw("LI-CELL-21700", date(2026, 10, d)) for d in range(1, 29)]
    assert sum(after) / len(after) > sum(before) / len(before) + 5


def test_static_policy_never_moves():
    assert replay.static_policy("WHL-SET", START) == STATIC_ORDERPOINTS["WHL-SET"]
    assert replay.static_policy("WHL-SET", date(2026, 7, 1)) == STATIC_ORDERPOINTS["WHL-SET"]


def test_lead_stats_only_use_receipts_known_on_the_day(dataset):
    early, _ = replay.lead_stats(dataset, "LI-CELL-21700", date(2026, 9, 1))
    late, _ = replay.lead_stats(dataset, "LI-CELL-21700", date(2026, 12, 1))
    assert early < late                         # the slip is only visible once cells arrive late


def test_lead_stats_refuses_without_history(dataset):
    with pytest.raises(ValueError):
        replay.lead_stats(dataset, "LI-CELL-21700", date(2023, 12, 1))


def test_dynamic_rule_follows_the_season(result):
    rules = result["dynamic_rules"]
    assert rules["2026-06"]["LI-CELL-21700"][0] > rules["2025-12"]["LI-CELL-21700"][0] * 1.5


def test_dynamic_target_respects_the_storage_limit(result):
    assert all(r["LI-CELL-21700"][1] <= 30_000 for r in result["dynamic_rules"].values())


def test_dynamic_beats_the_old_static_rule_on_service(result):
    s, d = result["static"]["parts"], result["dynamic"]["parts"]
    assert d["LI-CELL-21700"]["stockout_days"] < s["LI-CELL-21700"]["stockout_days"] / 4
    assert result["dynamic"]["bikes_lost_lower_bound"] < result["static"]["bikes_lost_lower_bound"]


def test_dynamic_holds_less_stock_than_a_hindsight_peak_rule(result):
    assert result["dynamic"]["avg_inventory_value_twd"] < result["static_peak"]["avg_inventory_value_twd"]


def test_simulation_keeps_quantities_consistent(dataset):
    out = replay.simulate(dataset, replay.static_policy, START, n_months=2)
    cell = out["LI-CELL-21700"]
    assert cell.days == 31 + 31 and len(cell.daily_on_hand) == cell.days
    assert 0 <= cell.unmet <= cell.demand and 0 <= cell.fill_rate <= 1


def test_cli_replay_writes_json(tmp_path, capsys):
    path = tmp_path / "replay.json"
    assert cli.main(["replay", "--no-prophet", "--out", str(path)]) == 0
    data = json.loads(path.read_text(encoding="utf-8"))
    assert {"static", "dynamic", "static_peak", "cells_daily"} <= data.keys()
    assert "LI-CELL-21700" in capsys.readouterr().out


# ---------- scheduler ----------
class Plan:
    def __init__(self, status: str) -> None:
        self.status = status


def test_plan_runs_once_per_month_then_only_detectors(store):
    calls = {"plan": 0, "events": 0}

    def run_plan():
        calls["plan"] += 1
        store.conn.execute(INSERT_RUN, ("r1", "2026-12-01T08:00:00", "DONE"))
        return Plan("DONE")

    def run_events():
        calls["events"] += 1
        return []

    out = scheduler.watch(store, lambda: datetime(2026, 12, 1, 8), run_plan, run_events,
                          interval=1, cycles=3, sleep=lambda s: None)
    assert calls == {"plan": 1, "events": 3}
    assert [r.planned for r in out] == [True, False, False]


def test_new_month_triggers_a_new_plan(store):
    store.conn.execute(INSERT_RUN, ("r1", "2026-11-01T08:00:00", "DONE"))
    assert not scheduler.plan_due(store, datetime(2026, 11, 20))
    assert scheduler.plan_due(store, datetime(2026, 12, 1))


def test_blocked_run_is_retried(store):
    store.conn.execute(INSERT_RUN, ("r1", "2026-12-01T08:00:00", "BLOCKED"))
    assert scheduler.plan_due(store, datetime(2026, 12, 1))


def test_failing_tick_is_audited_and_the_loop_goes_on(store):
    slept = []

    def boom():
        raise ConnectionError("Odoo not reachable")

    out = scheduler.watch(store, lambda: datetime(2026, 12, 1), boom, lambda: [],
                          interval=5, cycles=2, sleep=slept.append)
    assert [r.error for r in out] == ["ConnectionError: Odoo not reachable"] * 2
    assert slept == [5]                          # sleeps between ticks, not after the last
    assert len(store.rows("SELECT id FROM audit_log WHERE event='SCHEDULER_ERROR'")) == 2


def test_interval_must_be_positive(store):
    with pytest.raises(ValueError):
        scheduler.watch(store, datetime.now, lambda: None, lambda: [], interval=0, cycles=1)


def test_cli_watch_memory_backend_plans_then_detects(monkeypatch, capsys):
    monkeypatch.setenv("AEROBIKE_BACKEND", "memory")
    monkeypatch.setenv("AEROBIKE_STORE", ":memory:")
    assert cli.main(["watch", "--interval", "0.01", "--cycles", "2", "--agent", "scripted",
                     "--no-prophet", "--no-ai"]) == 0
    out = capsys.readouterr().out
    assert "[tick 1" in out and "plan DONE" in out
    assert "[tick 2" in out and "plan already done this month" in out
