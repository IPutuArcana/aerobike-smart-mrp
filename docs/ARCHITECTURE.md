# Architecture

## Components and trust boundary

```mermaid
flowchart LR
    subgraph Docker["docker compose"]
        PG[(PostgreSQL 15)]
        ODOO["Odoo 17<br/>Sales, Purchase,<br/>Inventory, MRP"]
        PG --- ODOO
    end
    subgraph Backend["Python backend (aerobike)"]
        ING["1 Ingest snapshot<br/>planning/ingest.py"]
        DQ["Quality gate<br/>governance/quality.py"]
        FC["2 Forecast<br/>Prophet + baselines"]
        CALC["3 BOM explode, SS, ROP<br/>4 Netting"]
        EVT["Events + shortage rule<br/>exceptions/"]
        CASE["Cases, HITL, audit<br/>exceptions/cases.py"]
        AG["5 LangGraph agent<br/>agent/graph.py"]
        TOOLS["Allowlisted tools<br/>Pydantic validation"]
        GW{{"OdooGateway<br/>TRUST BOUNDARY<br/>reads + DRAFT writes only"}}
        STORE[("Planning store (SQLite)<br/>plan_run, item_plan (lineage)<br/>exception_case, audit_log")]
    end
    GEM["Gemini (Google AI Studio)<br/>advice only"]
    HUMAN["Planner / Procurement Manager"]

    ODOO -- JSON-RPC --> GW
    GW --> ING --> DQ --> FC --> CALC
    CALC -- orderpoint min/max --> GW
    CALC --> STORE
    AG <-- tool choice --> GEM
    AG --> TOOLS --> GW
    EVT --> GW
    EVT --> CASE --> STORE
    EVT -- explain --> GEM
    HUMAN -- approve / reject --> CASE
    HUMAN -- confirm drafts --> ODOO
    GW -- draft MO / RFQ --> ODOO
```

Everything left of the gateway may be wrong (a model, a bug, injected text); nothing passes the
gateway except reads, orderpoint min/max, and draft orders tagged with the run id. Approvals
happen only in the case workflow (role-checked) and in Odoo (human confirms the draft).

## Division modules (`aerobike/divisions/`)

| Module | Division | Rule | Case kind -> owner | Called from |
|---|---|---|---|---|
| `sales.py` | Sales | order line > 25% of the bike's forecast | DEMAND_SPIKE -> Production Planner | `cli events` |
| `production.py` | Production | planned bikes vs 360/month; BOM where-used and open MOs | CAPACITY -> Production Planner | `planning/run.py`, `exceptions/events.py` |
| `storage.py` | Warehouse | cell Target capped at 30,000; peak after an emergency RFQ | STORAGE_LIMIT -> Warehouse Manager | `planning/run.py`, `exceptions/events.py` |
| `warehouse.py` | Warehouse | receipt > 2% short; Procurement re-check without the missing qty | SHORT_RECEIPT -> Warehouse Manager (+ SUPPLIER_SHORTAGE) | `cli events` |
| `finance.py` | Finance | committed spend + new value > NT$3.5M; 3-way match | BUDGET_OVERRUN, MATCH_EXCEPTION -> Finance Manager | `exceptions/events.py`, `agent/tools.py`, `cli events` |
| `kpi.py` | all | one KPI line per division | none | `cli kpi`, `cli demo` |

Every division rule is deterministic Python; the AI is not involved in any of them. All six
case kinds use the same state machine, role check, optimistic lock and audit log as the
Week 10 shortage case.

## Security module (`aerobike/security/`, Week 14)

| Piece | What it does | Called from |
|---|---|---|
| `odoo_roles.ROLES` | one Odoo login per role (staff and manager per department, plus `aerobike.bot`) with least-privilege groups | `cli seed-users` |
| `harden_finance_acls` | purchasing read-only on vendor bills and journal items (defect D11) | `seed_users` |
| `ensure_bot_group` | custom group "Aerobike / Planning Bot": reorder rules only (defect D13) | `seed_users` |
| `identity.authenticate` | logs the approver in to Odoo, reads their groups with `has_group` as that user, maps them to one case role; refuses IT admin and dual approver roles (D14) | `cli decide`, `tests/test_identity.py`, `tests/test_security_live.py` |
| `run_checks` | logs in as each user over JSON-RPC and tries 31 allowed and forbidden actions; DENIED only on Odoo `AccessError` | `cli security-check`, `tests/test_security_live.py` |

Two layers now guard the bot: Odoo's own access rights (server side) and our gateway
allowlist. Details and the permission matrix: [SECURITY.md](SECURITY.md).

## Odoo models used (17), and their PostgreSQL tables

| Odoo model | PostgreSQL table | Read / write | Used for |
|---|---|---|---|
| product.product | product_product | read | items, business key default_code |
| product.template | product_template | read | link to BOM and supplier |
| product.supplierinfo | product_supplierinfo | read | supplier, delay, MOQ, price |
| res.partner | res_partner | read | suppliers, customers |
| mrp.bom | mrp_bom | read | make items, produce_delay |
| mrp.bom.line | mrp_bom_line | read | components and quantities |
| mrp.production | mrp_production | create draft | draft work orders |
| sale.order / sale.order.line | sale_order / sale_order_line | read | demand history; Sales: large orders this month |
| stock.move | stock_move | read | depletion, receipts (lead time) |
| stock.quant | stock_quant | read | on hand, reserved |
| stock.warehouse | stock_warehouse | read | main stock location |
| stock.warehouse.orderpoint | stock_warehouse_orderpoint | write min/max | ROP and Target |
| purchase.order / purchase.order.line | purchase_order / purchase_order_line | read, create draft | open supply, approval dates, draft RFQs; Finance: committed spend |
| account.move / account.move.line | account_move / account_move_line | read only | Finance: draft vendor bills for the 3-way match (the bot never posts or pays) |

## Planning store schema

| Table | Key | Purpose | Integrity rules |
|---|---|---|---|
| plan_run | run_id | one row per monthly run | status in RUNNING, DONE, BLOCKED, FAILED |
| item_plan | (run_id, code) | numbers per item + sources_json (lineage) | FK run; CHECK quantities >= 0, target >= rop |
| draft_order | id; UNIQUE (run_id, code, source) | links Odoo drafts to the run or case | FK run; qty > 0 |
| exception_case | id; UNIQUE case_key | HITL cases with evidence and version | CHECK status and severity |
| audit_log | id | who, what, when, why | append-only triggers; FK case |
| processed_event | event_id | idempotency | primary key |
| po_snapshot | po_line_id | last seen PO dates for change detection | qty >= 0 |

## Pipeline timing (real Odoo, local Docker)

| Step | Time |
|---|---|
| Seed 36 months (288 sale orders, 288 POs, 586 stock moves) | about 2 minutes, once |
| Planning run with Prophet (2 SKUs x 4 models) | about 9 seconds |
| Gemini agent run (9 tool calls) | about 15 seconds including planning |
