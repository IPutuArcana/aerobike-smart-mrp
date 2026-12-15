"""Exception cases: state machine, role-checked human decisions, audit trail.

States (Week 10): NEW -> READY_FOR_REVIEW / NEEDS_VERIFICATION -> APPROVED /
REJECTED -> RECORDED. CLOSED_NO_ACTION when a recheck shows the problem is gone.

Controls:
  * illegal transitions are refused and logged
  * only the role that owns a case kind may decide it (AI advice is never approval)
  * optimistic locking: a decision names the version it saw; if another user
    changed the case first, the second decision fails with ConflictError
  * the status change and its audit row commit in one transaction
"""

from __future__ import annotations

import json
from typing import Any

from aerobike.config import (ROLE_FINANCE_MANAGER, ROLE_PROCUREMENT_MANAGER,
                             ROLE_PRODUCTION_PLANNER, ROLE_WAREHOUSE_MANAGER, USERS)
from aerobike.governance.store import Store, utc_now

TRANSITIONS: frozenset[tuple[str, str]] = frozenset({
    ("NEW", "READY_FOR_REVIEW"), ("NEW", "NEEDS_VERIFICATION"),
    ("NEEDS_VERIFICATION", "READY_FOR_REVIEW"), ("NEEDS_VERIFICATION", "CLOSED_NO_ACTION"),
    ("READY_FOR_REVIEW", "APPROVED"), ("READY_FOR_REVIEW", "REJECTED"),
    ("READY_FOR_REVIEW", "NEEDS_VERIFICATION"), ("READY_FOR_REVIEW", "CLOSED_NO_ACTION"),
    ("APPROVED", "RECORDED"), ("APPROVED", "NEEDS_VERIFICATION"),
    ("APPROVED", "CLOSED_NO_ACTION"), ("REJECTED", "RECORDED"),
})
DECISIONS = {"approve": "APPROVED", "reject": "REJECTED", "request_info": "NEEDS_VERIFICATION",
             "verified": "READY_FOR_REVIEW", "close": "CLOSED_NO_ACTION"}
OWNER_ROLES: dict[str, frozenset[str]] = {
    "SUPPLIER_SHORTAGE": frozenset({ROLE_PROCUREMENT_MANAGER}),
    "PLANNED_SHORTAGE": frozenset({ROLE_PROCUREMENT_MANAGER}),
    "AGENT_FLAG": frozenset({ROLE_PROCUREMENT_MANAGER, ROLE_PRODUCTION_PLANNER}),
    "PARAM_JUMP": frozenset({ROLE_PRODUCTION_PLANNER}),
    "DATA_QUALITY": frozenset({ROLE_PRODUCTION_PLANNER}),
    # cross-division cases (docs/BLUEPRINT.md section 4.4)
    "DEMAND_SPIKE": frozenset({ROLE_PRODUCTION_PLANNER}),       # Sales -> Production
    "CAPACITY": frozenset({ROLE_PRODUCTION_PLANNER}),           # Production
    "SHORT_RECEIPT": frozenset({ROLE_WAREHOUSE_MANAGER}),       # Warehouse -> Procurement
    "STORAGE_LIMIT": frozenset({ROLE_WAREHOUSE_MANAGER}),       # Procurement -> Warehouse
    "BUDGET_OVERRUN": frozenset({ROLE_FINANCE_MANAGER}),        # Procurement -> Finance
    "MATCH_EXCEPTION": frozenset({ROLE_FINANCE_MANAGER}),       # Warehouse + Purchase -> Finance
}


class InvalidTransition(ValueError):
    pass


class ConflictError(RuntimeError):
    """The case changed after the user loaded it (lost-update protection)."""


def open_case(store: Store, case_key: str, kind: str, product_code: str, severity: str,
              status: str, shortage_qty: float, evidence: dict[str, Any], actor: str,
              ai_note: str | None = None) -> tuple[int, bool]:
    """Create a case once per business key. Returns (case id, created?)."""
    now = utc_now()
    with store.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO exception_case(case_key, kind, product_code, severity, status, "
            "shortage_qty, evidence_json, ai_note, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(case_key) DO NOTHING",
            (case_key, kind, product_code, severity, status, shortage_qty,
             json.dumps(evidence, default=str, sort_keys=True), ai_note, now, now))
        created = cur.rowcount == 1
        case_id = conn.execute("SELECT id FROM exception_case WHERE case_key=?",
                               (case_key,)).fetchone()[0]
        store.audit(actor, "CASE_OPENED" if created else "DUPLICATE_CASE_IGNORED",
                    {"case_key": case_key, "status": status, "severity": severity}, case_id)
    return case_id, created


def get_case(store: Store, case_id: int) -> dict[str, Any]:
    row = store.one("SELECT * FROM exception_case WHERE id=?", (case_id,))
    if row is None:
        raise KeyError(f"case {case_id} not found")
    return row


def transition(store: Store, case_id: int, new_status: str, actor: str, note: str = "",
               expected_version: int | None = None, extra: dict[str, Any] | None = None,
               human: bool = False) -> dict:
    """Move a case to a new state atomically, with version check and audit.

    A refused change is audited AFTER the rollback, so the refusal itself is
    never lost (defect D2 in docs/TEST_REPORT.md).
    """
    try:
        with store.transaction() as conn:
            case = get_case(store, case_id)
            if (case["status"], new_status) not in TRANSITIONS:
                raise InvalidTransition(f"{case['status']} -> {new_status} is not allowed")
            version = case["version"] if expected_version is None else expected_version
            cur = conn.execute(
                "UPDATE exception_case SET status=?, version=version+1, updated_at=?, "
                "decided_by=COALESCE(?, decided_by), decision_note=COALESCE(?, decision_note) "
                "WHERE id=? AND version=?",
                (new_status, utc_now(), actor if human else None, note if human else None,
                 case_id, version))
            if cur.rowcount != 1:
                raise ConflictError(f"case {case_id} was changed by someone else; reload it")
            store.audit(actor, f"STATUS_{new_status}", {"from": case["status"], "note": note,
                                                        **(extra or {})}, case_id)
    except InvalidTransition as exc:
        store.audit(actor, "ILLEGAL_TRANSITION", {"to": new_status, "error": str(exc)}, case_id)
        raise
    except ConflictError:
        store.audit(actor, "CONCURRENT_UPDATE_REJECTED",
                    {"expected_version": expected_version, "to": new_status}, case_id)
        raise
    return get_case(store, case_id)


def decide(store: Store, case_id: int, user: str, decision: str, note: str = "",
           expected_version: int | None = None, role: str | None = None,
           auth: str = "none") -> dict:
    """A human decision. Checks identity and role before any state change.

    `role` is the role Odoo gave the authenticated login (aerobike/security/identity.py);
    without it the demo user table is used (in-memory backend and scripted demo only).
    `auth` records how the user was identified, so the audit log shows it.
    """
    case = get_case(store, case_id)
    role = role if auth != "none" else USERS.get(user)
    allowed = OWNER_ROLES.get(case["kind"], frozenset({ROLE_PROCUREMENT_MANAGER}))
    if decision not in DECISIONS:
        raise ValueError(f"unknown decision {decision}; use one of {sorted(DECISIONS)}")
    if role not in allowed:
        store.audit(user, "UNAUTHORIZED_ATTEMPT", {"decision": decision, "role": role,
                                                   "required": sorted(allowed), "auth": auth},
                    case_id)
        raise PermissionError(f"{user} ({role}) may not decide {case['kind']} cases")
    return transition(store, case_id, DECISIONS[decision], user, note or decision,
                      expected_version, {"role": role, "auth": auth}, human=True)
