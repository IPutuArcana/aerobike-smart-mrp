"""Planning store (SQLite): runs, lineage, exception cases, audit log.

Odoo remains the single source of truth for products, stock and orders. This
store only keeps what Odoo has no place for: why the system recommended
something (lineage), exception cases and their approvals, and the audit trail.

Integrity controls enforced by the database itself (Week 13):
  * PRIMARY KEY / UNIQUE   one plan row per (run, item); one case per case_key;
                           one draft per (run, item); one row per event id
  * FOREIGN KEY            item_plan, draft_order -> plan_run; audit -> case
  * CHECK                  non-negative quantities and lead times, allowed states
  * TRIGGER                audit_log is append-only (no UPDATE, no DELETE)
  * version column         optimistic locking for approvals (see cases.py)
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

CASE_STATES = ("NEW", "READY_FOR_REVIEW", "NEEDS_VERIFICATION", "APPROVED",
               "REJECTED", "RECORDED", "CLOSED_NO_ACTION")
_STATE_SQL = ", ".join(f"'{s}'" for s in CASE_STATES)

SCHEMA = f"""
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS plan_run (
    run_id           TEXT PRIMARY KEY,
    as_of            TEXT NOT NULL,
    data_snapshot_at TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('RUNNING','DONE','BLOCKED','FAILED')),
    params_json      TEXT NOT NULL DEFAULT '{{}}',
    created_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_plan (
    run_id         TEXT NOT NULL REFERENCES plan_run(run_id),
    code           TEXT NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('make','buy')),
    monthly_demand REAL NOT NULL CHECK (monthly_demand >= 0),
    sigma          REAL NOT NULL CHECK (sigma >= 0),
    lead_days      REAL NOT NULL CHECK (lead_days >= 0),
    sigma_lead     REAL NOT NULL CHECK (sigma_lead >= 0),
    safety_stock   REAL NOT NULL CHECK (safety_stock >= 0),
    rop            REAL NOT NULL CHECK (rop >= 0),
    target         REAL NOT NULL CHECK (target >= rop),
    on_hand        REAL NOT NULL CHECK (on_hand >= 0),
    reserved       REAL NOT NULL CHECK (reserved >= 0),
    incoming       REAL NOT NULL CHECK (incoming >= 0),
    order_qty      REAL NOT NULL CHECK (order_qty >= 0),
    severity       TEXT NOT NULL CHECK (severity IN ('OK','Warning','Critical')),
    forecast_model TEXT,
    param_status   TEXT NOT NULL DEFAULT 'APPLIED',
    sources_json   TEXT NOT NULL,
    PRIMARY KEY (run_id, code)
);
CREATE TABLE IF NOT EXISTS draft_order (
    id         INTEGER PRIMARY KEY,
    run_id     TEXT NOT NULL REFERENCES plan_run(run_id),
    code       TEXT NOT NULL,
    odoo_model TEXT NOT NULL CHECK (odoo_model IN ('mrp.production','purchase.order')),
    odoo_id    INTEGER NOT NULL,
    qty        REAL NOT NULL CHECK (qty > 0),
    value_twd  REAL NOT NULL CHECK (value_twd >= 0),
    source     TEXT NOT NULL DEFAULT 'agent',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (run_id, code, source)
);
CREATE TABLE IF NOT EXISTS exception_case (
    id            INTEGER PRIMARY KEY,
    case_key      TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL,
    product_code  TEXT NOT NULL,
    severity      TEXT NOT NULL CHECK (severity IN ('Warning','Critical','Info')),
    status        TEXT NOT NULL CHECK (status IN ({_STATE_SQL})),
    shortage_qty  REAL NOT NULL CHECK (shortage_qty >= 0),
    evidence_json TEXT NOT NULL,
    ai_note       TEXT,
    decided_by    TEXT,
    decision_note TEXT,
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL,
    actor       TEXT NOT NULL,
    event       TEXT NOT NULL,
    case_id     INTEGER REFERENCES exception_case(id),
    detail_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TABLE IF NOT EXISTS processed_event (
    event_id    TEXT PRIMARY KEY,
    received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS po_snapshot (
    po_line_id   INTEGER PRIMARY KEY,
    date_planned TEXT NOT NULL,
    product_qty  REAL NOT NULL CHECK (product_qty >= 0)
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._sp = 0

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Atomic unit of work: all statements commit together or none do.

        Nested calls become SAVEPOINTs inside the outer transaction.
        """
        if self.conn.in_transaction:
            self._sp += 1
            name = f"sp{self._sp}"
            self.conn.execute(f"SAVEPOINT {name}")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute(f"ROLLBACK TO {name}")
                self.conn.execute(f"RELEASE {name}")
                raise
            self.conn.execute(f"RELEASE {name}")
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def audit(self, actor: str, event: str, detail: dict[str, Any],
              case_id: int | None = None) -> None:
        self.conn.execute(
            "INSERT INTO audit_log(at, actor, event, case_id, detail_json) VALUES (?,?,?,?,?)",
            (utc_now(), actor, event, case_id, json.dumps(detail, default=str, sort_keys=True)))

    def rows(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None
