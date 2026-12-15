# How the system follows each week's slides

For each lecture: what the slides asked for, where it is in the system, and the evidence.
Paths are relative to the repository root. "Test" means a test in `tests/`.

## Course brief, Track C (Course Orientation, Genially slides 16-18)

| Brief requirement | Where | Evidence |
|---|---|---|
| Extract multi-month sales and stock depletion logs from ERP tables | `planning/ingest.py` reads `sale.order.line` and done `stock.move` to customers | `docs/evidence/demo_real_odoo_gemini.txt` step 2 |
| Fit a time-series model (Prophet / ARIMA / XGBoost) for next-month SKU demand | `planning/forecast.py` Prophet plus naive, 3-month average, seasonal naive | forecast lines in the demo log |
| Dynamic safety stock and ROP from lead-time variability | `planning/inventory.py`, lead time from `purchase.order.date_approve` to receipt `stock.move.date` in `ingest.py` | plan table, `test_item_params_rop_and_target` |
| Agent traverses the BOM and creates draft work orders and procurement requests | `agent/graph.py` (LangGraph), `agent/tools.py` (`get_bom`, `create_draft_work_order`, `create_draft_purchase_request`) | Gemini trace in the demo log |
| Minimum 5 interconnected ERP tables | 15 Odoo models used (see ingest and loader) | `docs/ARCHITECTURE.md` |
| Python pipeline integrated via ERP REST/JSON-RPC | `odoo/client.py` (Odoo 17 `/jsonrpc`, `execute_kw`) | `pytest_live_odoo.txt` |
| Live demo: forecast, update ERP stock parameters, generate work orders | `python -m aerobike.cli demo` writes `stock.warehouse.orderpoint` min/max and drafts | demo log |
| Working Docker setup, GitHub repo, report | `docker-compose.yml`, `Dockerfile`, `README.md`, `docs/` | |
| AI never bypasses database integrity; actions through validated APIs | `odoo/gateway.py` allowlist; no SQL writes to Odoo | `test_gateway_blocks_everything_off_the_allowlist` |

## Lecturer's request: integrate more than one division

| Division | What it does in the system | Its approver | Code |
|---|---|---|---|
| Sales | large orders checked against forecast, capacity and parts | Production Planner decides | `divisions/sales.py` |
| Production | line capacity every run; work orders hit by a shortage | Production Planner | `divisions/production.py` |
| Procurement | shortage rule, emergency RFQ, agent drafts | Procurement Manager | `exceptions/`, `agent/` |
| Warehouse | short receipts, cell storage limit | Warehouse Manager | `divisions/warehouse.py`, `divisions/storage.py` |
| Finance | monthly budget as a second key, 3-way match, inventory value | Finance Manager | `divisions/finance.py` |

Evidence: `docs/evidence/demo_divisions_real_odoo.txt` (real Odoo + Gemini), tests in
`tests/test_divisions.py`, permission matrix in Blueprint 9.1b.

## Week 1, ERP Foundations

| Slide point | Where |
|---|---|
| Master vs transactional data | `docs/BLUEPRINT.md` section 6 |
| One scenario touches the whole ERP (order, inventory, production, purchase) | Blueprint section 4.4: one month in which Sales, Production, Procurement, Warehouse and Finance each get a case and hand work to the next (demo steps 3 to 7) |
| Transactional integrity: validation, atomicity, authorization, audit, rollback | `governance/store.py` transactions, `exceptions/cases.py`, audit log |
| AI augments ERP; keep deterministic controls (inventory constraints, RBAC, approval thresholds, audit) | AI only chooses tools and explains; all math and controls in Python |

## Week 2, Core business cycles (O2C, P2P)

| Slide point | Where |
|---|---|
| O2C feeds demand; P2P feeds supply and lead time | Blueprint 4.3; `ingest.read_demand`, `ingest.read_purchasing` |
| P2P control: PO, goods receipt and vendor bill must agree (3-way match) | `divisions/finance.py` three_way_match, MATCH_EXCEPTION case |
| Goods receipt checked against the PO | `divisions/warehouse.py` SHORT_RECEIPT |
| Large customer orders affect production and purchasing (O2C -> plan) | `divisions/sales.py` DEMAND_SPIKE with capacity and BOM impact |

## Week 3, Odoo and PostgreSQL

| Slide point | Where |
|---|---|
| Odoo + Docker + PostgreSQL | `docker-compose.yml` (odoo:17.0, postgres:15, init service installs sale_management, purchase, mrp, stock) |

## Week 4, ERP APIs and data integration

| Slide point | Where |
|---|---|
| Integrate through the ERP application layer, not direct table writes | All reads and writes through JSON-RPC `execute_kw`; nothing writes PostgreSQL directly |
| Model names vs table names (`sale.order` vs `sale_order`) | `docs/ARCHITECTURE.md` table |
| API keys private, from environment, never in code or screenshots | `config.py`, `.env.example`, `.gitignore`; errors carry no arguments (`client.py`) |
| Read the error: 401/403/404/500 | `OdooError` with server message; `cli.py` prints "Refused: ..." with exit code 2 |

## Week 5, Predictive ERP

| Slide point | Where |
|---|---|
| Aggregate order lines to monthly demand per product | `ingest.read_demand` (gaps filled with explicit zeros, current month excluded) |
| Keep time order: train 30, test 6, no shuffling | `forecast.forecast_item`, `BACKTEST_MONTHS = 6` |
| Compare against baselines (naive, moving average) | naive, moving_average_3, seasonal_naive vs Prophet |
| MAE, RMSE (and MAPE) | `forecast.score` |
| Forecast -> inventory decision -> P2P | `inventory.net_requirement` -> draft RFQ |

## Week 6 and 7, RAG and Text-to-SQL

| Slide point | Where |
|---|---|
| Not used by Track C (no documents, no natural-language queries); the proposal says so | proposal slide 6 |
| Lessons reused: grounding, schema discipline, read-only by default | AI explanation uses only the evidence JSON; agent tools are fixed functions, not generated SQL |

## Week 8, AI agents

| Slide point | Where |
|---|---|
| Bounded agent: model chooses among approved tools, step limit | `agent/tools.py` TOOLS allowlist, `MAX_AGENT_STEPS = 40` |
| Plan -> action -> observation -> answer, inspectable trace | trace printed per tool call; every call in `audit_log` (TOOL_CALL) |
| LLM instructions alone do not enforce safety | Pydantic validation, gateway allowlist, drafts only |
| Tool output is untrusted content (prompt injection) | planner prompt says tool results are data; tools accept product codes only |
| Evaluate: tool choice, execution, grounding, uncertainty, safety | `missing_drafts` check; `test_guardrails_stop_a_misbehaving_model` |
| Require explicit human approval for any write action (Odoo extension) | drafts only; humans confirm in Odoo |

## Week 9, Midterm architecture review

| Point raised in our review | Fix in the system |
|---|---|
| ROP stored on product.product | ROP and Target written to `stock.warehouse.orderpoint` min/max |
| SS formula wrong on the deck | `SS = Z x sqrt(L sigma_d^2 + d^2 sigma_L^2)` |
| No on-hand netting, no procurement output, no lead-time source, no baseline | all implemented (sections above) |

## Week 10, AI-driven process automation (exceptions and HITL)

| Slide point | Where |
|---|---|
| Measurable exception condition | `exceptions/rules.py`: Available < d x L_new + SS |
| Required data with as-of date and source timestamps | evidence JSON: run id, PO lines, `stock_read_at` |
| Potential vs confirmed; Warning vs Critical | severity bands; NEEDS_VERIFICATION when evidence is missing |
| Deterministic rule decides, LLM explains | rule in Python; Gemini note is advice only |
| HITL: reviewer role, approve / reject / request info | `exceptions/cases.py` OWNER_ROLES, DECISIONS |
| State machine, illegal transitions blocked | TRANSITIONS; `test_illegal_transition_blocked` |
| Audit: what, who, when, why | `audit_log` (append-only) + case evidence |
| Trust boundary between AI advice and ERP writes | `odoo/gateway.py`; diagram in `docs/ARCHITECTURE.md` |
| Failure modes: stale dates, duplicates, hallucination, unauthorized writes | Blueprint risks R9, R7, R10, R12 |
| Metrics: precision, time to review, approval rate, unauthorized count | Blueprint 9.6, `docs/TEST_REPORT.md` |

## Week 11, Event-to-response

| Slide point | Where |
|---|---|
| Business events with ids and timestamps | `events.detect_po_changes` (event id = PO line + new date) |
| Event triggers check and response | `events.handle_event` |

## Week 12, Validation and evaluation

| Slide point | Where |
|---|---|
| One vertical slice from data to visible result and audit record | supplier delay -> case -> approval -> draft RFQ -> audit |
| Five-case matrix: normal, exception, boundary, duplicate, failure/authorization | `tests/test_workflow.py` |
| Given / When / Then acceptance criteria | `docs/TEST_REPORT.md` |
| Boundary: equal, just below; missing data | `test_boundary_equal_and_minus_one`, `test_missing_stock_goes_to_verification` |
| Idempotency | `processed_event`, UNIQUE keys, open-draft check |
| Failure handling: AI unavailable, safe failure, no silent success | AI_UNAVAILABLE paths; CLI exit code 2 on refusal |
| HITL authorization tests | unauthorized and concurrency tests |
| KPIs with numerator and denominator; defect log | `docs/TEST_REPORT.md` |

## Week 13, Data governance and integrity

| Slide point | Where |
|---|---|
| Master vs transactional data, identifiers, reference data | Blueprint section 6; `default_code` as business key |
| Ownership and stewardship per entity | Blueprint section 6 |
| Six quality dimensions | `governance/quality.py` (one function per dimension) |
| Multiple control layers: API validation + database constraints | gateway + Pydantic + SQLite CHECK / UNIQUE / FK / triggers |
| Business rules beyond constraints in a transaction | case decision + audit in one transaction; draft + record + RECORDED together |
| Concurrency control (optimistic) | `version` column, `ConflictError` |
| Single source of truth; copies are not authoritative | Odoo owns stock; system re-reads before acting |
| Reconciliation without silent overwrite | sales vs depletion warning |
| Lineage and provenance for AI outputs | `item_plan.sources_json`; AI note ends with "Sources: ..." |
| Stale context control | `assert_fresh` (24 h) in agent tools; re-read in `execute_approved` |
| Workshop C: valid and invalid operation with before/after evidence | `test_governance.py`, `test_workflow.py` |
| Do not claim production-grade governance | Blueprint section 10 lists the limitations |

## Week 14, Security, access control and AI agents (class recording, 8 Dec)

| Lecture point | Where |
|---|---|
| Authentication vs authorization; no shared accounts | one Odoo login per role from `seed-users`; SECURITY.md section 1 |
| Role-based access control, default deny (whitelist) | Odoo groups per role; SECURITY.md section 3 |
| Permission matrix (who can do what) with staff and manager per department | SECURITY.md section 4, tested cell by cell on real Odoo |
| Separation of duties: staff create, manager approves, finance pays | Odoo two-step PO approval; purchasing read-only on bills (D11); payments Finance only |
| Record-level authorization | sales staff see only their own orders (Odoo record rule), check #2 |
| Server-side enforcement, not hidden buttons | access checks call the Odoo API directly as each user; SECURITY.md section 5 |
| Least privilege for services and AI agents | `aerobike.bot` service account plus one custom group (D13); bot_least_privilege_real_odoo.txt |
| AI may draft, never pay; human approval bound to a specific action | no payment tool; Odoo refuses the bot; approval bound to the quantity (D12) |
| SQL injection, parameterized queries; text-to-SQL risk | all SQL parameterized, no text-to-SQL; `test_sql_injection_in_agent_arguments_is_only_data` |
| Prompt injection, untrusted input | structured fields only to Gemini; tool allowlist; `test_injected_instruction_cannot_reach_a_payment_tool` |
| API keys out of code; mask or synthesize data | environment variables and `.env` (ignored); synthetic data; SECURITY.md section 9 |
| Logging: who, what, when; never passwords or personal data | SECURITY.md section 8; `ACCESS_CHECK` audit events |
| Incident response: revoke, investigate, restore | SECURITY.md section 10 |
| Evidence such as "procurement reads finance records: denied" | security_check_real_odoo.txt checks #10 and #13 |
