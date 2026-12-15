"""Shared fixtures: a seeded in-memory Odoo, a fresh planning store, a gateway.

No network and no Gemini calls: the LLM is replaced by stub planners/explainers.
"""

from __future__ import annotations

import pytest

from aerobike.data.generator import generate
from aerobike.data.loader import load
from aerobike.governance.store import Store
from aerobike.odoo.gateway import OdooGateway
from aerobike.odoo.memory import InMemoryOdoo
from aerobike.planning import forecast as fc
from aerobike.planning.run import run_planning

BASELINES = {k: v for k, v in fc.MODELS.items() if k != "prophet"}


@pytest.fixture(scope="session")
def dataset():
    return generate(42)


@pytest.fixture
def odoo(dataset):
    o = InMemoryOdoo()
    load(o, dataset)
    return o


@pytest.fixture
def store():
    return Store(":memory:")


@pytest.fixture
def gw(odoo, store):
    return OdooGateway(odoo, lambda kind, detail: store.audit("aerobike.bot", kind, detail))


@pytest.fixture
def plan(gw, store, dataset):
    return run_planning(gw, store, dataset.as_of, BASELINES)


def events(store, name=None):
    sql = "SELECT event FROM audit_log" + (" WHERE event=?" if name else "")
    return [r["event"] for r in store.rows(sql, (name,) if name else ())]
