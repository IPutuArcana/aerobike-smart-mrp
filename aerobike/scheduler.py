"""Scheduler: runs the event detectors and the monthly plan without anyone typing a command.

    python -m aerobike.cli watch --interval 60          (or the docker-compose `scheduler` service)

Every tick:
  1. If no successful plan run exists for the current month, run the monthly plan once
     (the "1st working day" job of BLUEPRINT 4.1). A BLOCKED run is retried next tick.
  2. Run every division's detector (sales, warehouse, finance, supplier dates). The
     detectors are idempotent (processed_event + unique case keys), so a tick that finds
     nothing changes nothing.
A failing tick (Odoo down, network error) is logged to the audit trail and the loop goes
on; it reconnects on the next tick. Approvals are never automatic: the scheduler only
opens cases and drafts, exactly like the manual commands.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from aerobike.governance.store import Store

log = logging.getLogger(__name__)
ACTOR = "aerobike.scheduler"


@dataclass(frozen=True)
class TickResult:
    planned: bool
    plan_status: str | None
    events: int
    error: str | None = None


def plan_due(store: Store, as_of: datetime) -> bool:
    """True when this month has no finished (DONE) plan run yet."""
    done = store.rows("SELECT run_id FROM plan_run WHERE status='DONE' AND substr(as_of,1,7)=?",
                      (f"{as_of:%Y-%m}",))
    return not done


def tick(store: Store, as_of: datetime, run_plan: Callable[[], Any],
         run_events: Callable[[], list]) -> TickResult:
    """One scheduler pass. Never raises: errors are audited and returned."""
    planned, plan_status = False, None
    try:
        if plan_due(store, as_of):
            res = run_plan()
            planned, plan_status = True, getattr(res, "status", None)
            store.audit(ACTOR, "SCHEDULER_PLAN", {"as_of": as_of.isoformat(),
                                                   "status": plan_status})
        events = run_events() or []
        return TickResult(planned, plan_status, len(events))
    except Exception as exc:          # the loop must survive an outage; the error is recorded
        log.warning("scheduler tick failed: %s", exc)
        store.audit(ACTOR, "SCHEDULER_ERROR", {"as_of": as_of.isoformat(),
                                                "error": f"{type(exc).__name__}: {exc}"})
        return TickResult(planned, plan_status, 0, f"{type(exc).__name__}: {exc}")


def watch(store: Store, as_of: Callable[[], datetime], run_plan: Callable[[], Any],
          run_events: Callable[[], list], interval: float, cycles: int | None = None,
          sleep: Callable[[float], None] = time.sleep,
          report: Callable[[int, TickResult], None] | None = None) -> list[TickResult]:
    """Tick every `interval` seconds; `cycles=None` runs until stopped (Ctrl+C / container stop)."""
    if interval <= 0:
        raise ValueError("interval must be > 0 seconds")
    results: list[TickResult] = []
    n = 0
    while cycles is None or n < cycles:
        n += 1
        result = tick(store, as_of(), run_plan, run_events)
        results.append(result)
        if report:
            report(n, result)
        if cycles is None or n < cycles:
            sleep(interval)
    return results
