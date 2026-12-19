# Aerobike Smart MRP

AI-augmented demand planning and smart MRP on Odoo 17 (ERP course, Track C).
Case: Aerobike, a fictional e-bike assembly plant whose imported lithium cells keep arriving late.

Every month the system forecasts bike demand (Prophet against three baselines), explodes it
through a three-level bill of materials, recalculates safety stock and reorder points from real
lead-time history, writes them to Odoo reordering rules, nets stock, and lets a Gemini-driven
LangGraph agent create DRAFT work orders and DRAFT purchase orders. Between runs it detects
supplier delays, opens exception cases, and waits for the Procurement Manager to approve.
Five divisions are connected, each with its own rule and approver: Sales (large orders),
Production (line capacity, work orders at risk), Procurement (shortages, RFQs), Warehouse
(short receipts, cell storage limit) and Finance (monthly budget as a second key, 3-way match).
AI advises; Python calculates; people approve.

* Business case, scenarios, risks and controls: [docs/BLUEPRINT.md](docs/BLUEPRINT.md)
* Architecture and trust boundary: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
* How each week's slides are followed: [docs/SLIDE_COMPLIANCE.md](docs/SLIDE_COMPLIANCE.md)
* Test plan, results, KPIs and defect log: [docs/TEST_REPORT.md](docs/TEST_REPORT.md)
* Real run logs: [docs/evidence/](docs/evidence/)
* Final report draft: [docs/FINAL_REPORT_DRAFT.md](docs/FINAL_REPORT_DRAFT.md); as-is / to-be BPMN in [docs/diagrams/](docs/diagrams/) (`python docs/diagrams/bpmn_workflows.py` redraws them), ERD and AI-position figure (`python docs/diagrams/report_figures.py`); Odoo screenshots in [docs/screenshots/](docs/screenshots/)

## Quick start (Docker, real Odoo)

```powershell
copy .env.example .env                       # then edit passwords
docker compose up -d db odoo
docker compose --profile init run --rm odoo-init      # first time: database + modules
python -m venv .venv; .\.venv\Scripts\activate
pip install -r requirements.txt
$env:AEROBIKE_BACKEND = "odoo"
python -m aerobike.cli seed                  # 36 months of history (about 2 minutes)
python -m aerobike.cli demo                  # the whole story, with Gemini if the key is set
```

Week 14 security (one Odoo login per role, Odoo-side permission checks):

```powershell
$env:AEROBIKE_STAFF_PASSWORD = "..."         # demo password for the staff logins (also in .env)
python -m aerobike.cli seed-users            # as admin: staff + manager per department, bot account
python -m aerobike.cli security-check        # logs in as each role; Odoo must refuse forbidden actions
$env:ODOO_USER = "aerobike.bot"; $env:ODOO_PASSWORD = $env:AEROBIKE_STAFF_PASSWORD
python -m aerobike.cli plan                  # the bot plans without admin rights
```

See [docs/SECURITY.md](docs/SECURITY.md) for the policy and permission matrix. The demo
commands that stand in for people (`sales-order`, `receive`, `bill`) still need admin.

Open http://localhost:8069 (admin / admin on a new database) to see the reordering rules,
draft manufacturing orders and draft RFQs the system created (origin starts with AEROBIKE-PLAN).

Step by step instead of `demo` (case ids differ per run: read them from `cases`):

```powershell
python -m aerobike.cli plan --agent gemini   # forecast, line capacity, SS/ROP, netting, agent drafts
python -m aerobike.cli events                # first call records the open PO dates

# Sales -> Production
python -m aerobike.cli sales-order           # a dealer orders 120 AB-TRAIL
python -m aerobike.cli events                # DEMAND_SPIKE case for the planner
# on the Odoo backend, decide asks for the approver's own Odoo password (hidden prompt)
# and takes the role from Odoo; set AEROBIKE_APPROVER_PASSWORD to script it
python -m aerobike.cli decide <id> --user tsai.sales --decision approve     # refused (own order)
python -m aerobike.cli decide <id> --user wang.planner --decision approve

# Procurement -> Finance -> Warehouse
python -m aerobike.cli supplier-delay        # buyer enters: cells late, lead time 30 -> 40
python -m aerobike.cli events                # SUPPLIER_SHORTAGE case
python -m aerobike.cli decide <id> --user lin.buyer --decision approve      # refused
python -m aerobike.cli decide <id> --user chen.manager --decision approve   # allowed
python -m aerobike.cli act <id>              # WAITING_FINANCE: over the monthly budget
python -m aerobike.cli decide <budget id> --user huang.finance --decision approve
python -m aerobike.cli act <id>              # one draft RFQ; STORAGE_LIMIT case for the warehouse

# Warehouse -> Procurement, then Finance
python -m aerobike.cli receive               # wheel-set PO confirmed, only 80% delivered
python -m aerobike.cli events                # SHORT_RECEIPT + procurement re-check
python -m aerobike.cli bill                  # supplier bills the full order at +4.5%
python -m aerobike.cli events                # MATCH_EXCEPTION for Finance

python -m aerobike.cli kpi                   # one KPI line per division
python -m aerobike.cli cases
python -m aerobike.cli audit
```

`sales-order`, `supplier-delay`, `receive` and `bill` stand in for people typing into Odoo;
you can also do those steps in the Odoo screens and then run `events`.

**Scheduler (no typing).** `python -m aerobike.cli watch --interval 60` runs the monthly plan once
per month and every division's detector on each tick; it survives an Odoo outage and reconnects.
In Docker: `docker compose --profile scheduler up -d scheduler`.

**Static against dynamic rule.** `python -m aerobike.cli replay --out docs/evidence/replay_results.json`
replays 12 months day by day with the old fixed min / max and with the monthly dynamic rule
(no Odoo needed; about 2 minutes with Prophet, seconds with `--no-prophet`).

Options: `--agent scripted` runs a fixed BOM walk with the same tools (labelled as a fallback,
not AI); `--no-prophet` uses the baselines only; `--no-ai` skips the Gemini explanation.

## Without Docker

`AEROBIKE_BACKEND=memory python -m aerobike.cli demo --agent scripted` runs the same code against
an in-memory stand-in that answers the same Odoo calls. It is a simulation for tests and
offline practice, not a replacement for Odoo.

## Tests

```powershell
pytest --cov=aerobike                        # unit + integration + end to end (in memory)
$env:AEROBIKE_LIVE_ODOO = "1"; pytest tests/test_odoo_live.py   # against running Odoo
```

## Layout

```
aerobike/
  config.py          all policy thresholds (service level, limits, roles)
  catalog.py         master data used to seed Odoo
  data/              synthetic history generator and Odoo loader
  odoo/              JSON-RPC client, in-memory stand-in, write gateway (trust boundary)
  planning/          ingest, forecast, BOM, SS/ROP/netting, monthly run
  exceptions/        shortage rule, HITL case workflow, supplier events
  divisions/         Sales, Production, Warehouse, Finance rules and KPIs
  governance/        planning store constraints, data quality gate, freshness
  agent/             LangGraph loop, allowlisted tools, Gemini wrapper
  security/          Week 14: Odoo logins per role, least privilege, access checks
  cli.py             command line
tests/               pytest suite
docs/                blueprint, architecture, security policy, slide mapping, test report, evidence,
                     final report draft, BPMN diagrams, screenshots
```

## Team

Zulaekha Preshanda (F15218803), Brandon Jaya Susanto (F15218801), Nicholas Enfarin (F15218802),
Yan-Jun Lai (M15218017), I Putu Arcana (F15218804).

Synthetic data: results show the pipeline works end to end, not real-world accuracy.
