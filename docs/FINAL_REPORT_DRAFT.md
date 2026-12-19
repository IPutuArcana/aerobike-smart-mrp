# Aerobike Smart MRP: AI-Assisted Dynamic Demand Planning in Odoo

Final report (draft), ERP course, Track C: Dynamic Demand Planning and Smart MRP.
Team: Zulaekha Preshanda, Brandon Jaya Susanto, Nicholas Enfarin, Yan-Jun Lai, I Putu Arcana.

The sections follow the order the lecturer gave in class on 8 Dec 2026. Every number in this
report comes from a saved run in `docs/evidence/`. Aerobike and all partners are fictional and
the data is synthetic (fixed random seed 42).

---

## 1. Problem, motivation and objectives

**Problem.** Aerobike assembles two e-bikes (AB-CITY, AB-TRAIL) in Taichung, about 290 bikes a
month, with a strong riding season (up to 1.35x in May to July, 0.65x in January). The critical
part is an imported 21700 lithium cell from one supplier in Shenzhen. Reorder points in Odoo were
set once a year by hand. They are too low in summer, so the line stops for missing parts, and too
high in winter, so cash sits in cells and motors. The cell lead time moves between 25 and 45 days
and has averaged about 40 days since September 2026. A static rule sees neither change.

**Motivation.** The information needed to react is already in the ERP (sales, stock moves, PO
dates, bills of material), but every department looks at it separately and late: the buyer hears
about a delay by e-mail, production hears about it when the line stops, finance pays a bill
without knowing the receipt was short.

**Objectives (measurable).**

| # | Objective | Target | Result (section 11) |
|---|---|---|---|
| O1 | Monthly forecast good enough to plan with | MAPE <= 25% on the last 6 months | AB-CITY 12.1%, AB-TRAIL 9.9% |
| O2 | Reorder points that follow demand and lead time | min / max recomputed every month for all 11 items; big jumps reviewed by a person | 8 applied by the bot, 3 held for the planner (change > 60%) |
| O3 | A supplier delay becomes a decision, not an e-mail | case opened at the next event check, with evidence | 0.19 s from event to case |
| O4 | The AI never acts alone | 0 unauthorized approvals, 0 blocked calls reaching Odoo | 0 and 0 |
| O5 | Each division sees the problems that are theirs | Sales, Production, Procurement, Warehouse, Finance each have a rule, a case and an approver | 13 cases across 5 divisions in one run |
| O6 | Fewer stockouts without simply holding more stock | fewer stockout days than the current static rule, at less stock than a static rule set for the peak | cells: 99 -> 10 stockout days a year; stock 52% below the peak rule |

**Business benefit, in numbers.** We replayed the last 12 months (Dec 2025 to Nov 2026) twice on
the same demand and the same supplier delays: once with the reorder rule Aerobike uses today
and once with the monthly dynamic rule (section 11). The dynamic rule cut the days without
lithium cells from 99 to 10 and the bikes that could not be built for a missing bought part from
at least 1,404 to at least 107. At an average gross margin of about NT$23,400 a bike, those
1,297 bikes are about NT$30M of margin a year. The price is more stock: about NT$2.1M more on
average, which costs about NT$0.5M a year to hold at a 25% holding rate. These are results on
synthetic data and assume the assembly line can build what is sold (the CAPACITY case asks for
the overtime that needs); they show the size of the effect, not a forecast of real savings.

## 2. Current workflow and how AI changes it

Figure 1 (`docs/diagrams/AsIs_workflow.png`) shows the current process in BPMN 2.0. Seven pain
points are marked in red: min / max set once a year by hand; the forecast travels as an
e-mailed spreadsheet; a supplier delay is found days later; PO quantity by experience with
approval by chat; short receipts on paper; production learns of a shortage when the line stops;
bills paid without a 3-way match (and in standard Odoo a buyer can also enter bills). Points 1
and 3 come from the case brief; the others are our assumption of a typical small plant.

Figure 2 (`docs/diagrams/ToBe_workflow.png`) shows the new process. Six changes are marked in
green. In short:

* **Planning** becomes a monthly run (data checks, forecast, safety stock, reorder point and
  target) whose results are written to Odoo as the reorder rule min / max.
* **AI** prepares draft work orders and draft RFQs and explains exceptions; it never confirms,
  approves or pays.
* **Events** (supplier date change, large sales order, receipt, vendor bill) open exception
  cases for the division that owns them, and cases hand work to each other across divisions.
* **People** approve: only the owning manager, logged in to Odoo, can decide a case; Odoo's
  own two-step PO approval and access rights stop the buyer and the bot.

**One workflow per division.** Five divisions with different rules could easily become five
separate processes. We kept one case life cycle for all of them (trigger, deterministic rule,
case with evidence, the division's approver decides, hand-off to the next division) and let only
the rule, the threshold and the approver change. Appendix B draws each division's workflow in
BPMN 2.0 with its rules and controls (Figures B1 to B5): Sales (large dealer order), Production
(line capacity), Procurement (supplier delay), Warehouse (short delivery and room limit) and
Finance (3-way match and budget).

**As-is against to-be, measured.** The table compares the two processes on the same 12 months
of demand and supplier delays (replay in section 11) and on the real system's timings.

| Measure | As-is (static min / max, e-mail) | To-be (dynamic, cases) |
|---|---|---|
| Days without lithium cells, Dec 2025 to Nov 2026 | 99 | 10 |
| Cell fill rate (demand served from stock) | 70.6% | 97.8% |
| Bikes not built for a missing bought part (at least) | 1,404 | 107 |
| Average value of bought parts in stock | NT$2.34M | NT$4.45M |
| Supplier delay to a decision on the table | days (found by e-mail) | 0.19 s to an open case |
| Short receipt or wrong bill found | at payment, if at all | at receipt / at bill entry, as a case |
| Who approves an emergency purchase | by chat, no record | Procurement Manager, then Finance, all logged |

## 3. System design: database and data flow

**Components.** Odoo 17 Community (Sales, Purchase, Inventory, Manufacturing, Invoicing) on
PostgreSQL 15 is the system of record. A Python backend (`aerobike/`) runs beside it in Docker
and talks to Odoo only over JSON-RPC through one gateway class (`odoo/gateway.py`). The gateway
is the trust boundary: everything behind it may be wrong (a model, a bug, injected text), so only
reads, reorder-rule values and draft orders tagged with the run id may pass.

Figure 3 (`docs/diagrams/ERD.png`) is the crow's-foot ERD of both databases: the 19 Odoo tables
we read or write and our 7 planning-store tables. References from our store into Odoo (for
example `item_plan.code` to `product_product.default_code`) are marked LK (logical key): they
cross two databases, so the code checks them instead of a foreign key.

**Data in Odoo (17 models).** For example `sale.order.line` (demand history), `stock.move` and
`stock.quant` (stock and receipts), `purchase.order(.line)` (open supply, lead times),
`mrp.bom(.line)` (bill of material), `product.supplierinfo` (price, minimum order, supplier lead
time), `stock.warehouse.orderpoint` (min / max), `account.move` (vendor bills). The full list
with PostgreSQL table names is in ARCHITECTURE.md.

**Planning store (SQLite, our own data).** `plan_run`, `item_plan` (every number with the Odoo
record ids it came from, so each result can be traced), `exception_case` (state machine with a
version for locking), `processed_event` (the same event never opens two cases), `po_snapshot`,
and `audit_log`, which database triggers make append-only.

**Data flow.** Odoo -> snapshot -> 6 data-quality checks (uniqueness, referential integrity,
completeness, validity, consistency, timeliness; a blocking failure stops the run) -> forecast ->
BOM explosion -> safety stock, reorder point, target -> netting -> min / max back to Odoo and
requirements to the agent -> draft MO / RFQ in Odoo. Between runs, `events` reads changes from
Odoo, applies each division's rule and opens cases.

## 4. How AI is part of the system

Figure 4 (`docs/diagrams/AI_position.png`) shows where the three AI parts sit in the flow, the
gateway they cannot pass, and where people approve.

| AI part | What it does | What it may not do | Code |
|---|---|---|---|
| Prophet + baselines (machine learning) | Forecasts monthly bike demand; competes with naive, seasonal naive and moving average on the last 6 months; the lowest MAPE wins, and if no model is within 25% the last parameters are kept | Set quantities directly; the formulas do that | `planning/forecast.py` |
| LangGraph agent with Gemini | Reads the requirement list and decides which tool to call: `list_requirements`, `get_bom`, `create_draft_work_order`, `create_draft_purchase_request`, `flag_exception`, `finish` | Any other action. Tools take only a product code; quantities come from the plan; at most 40 steps; a completeness check lists anything it skipped | `agent/graph.py`, `agent/tools.py` |
| Gemini explainer | Writes a short explanation on a shortage case for the manager, ending with the sources (plan run, PO lines, stock read time) | Change a number or a state; its text is stored as advice only | `agent/llm.py`, `exceptions/events.py` |

In the live run the agent made 10 tool calls and created 2 draft work orders (253 AB-CITY,
370 battery packs) and 3 draft RFQs (405 controllers, 164 mid-drive motors, 372 wheel sets),
with nothing missing. Formulas, not AI, compute every quantity:
SS = Z x sqrt(L x sigma_d^2 + d^2 x sigma_L^2) with Z = 1.65 (95% service), ROP = d x L + SS,
Target = ROP + next month's demand. We do not use RAG: our inputs are structured ERP records
read exactly through the API, and the explainer is grounded on the rows we pass it.

## 5. Exception detection

Every rule is deterministic and every case has one owner role (`exceptions/cases.py`).

| Division | Rule | Case, owner |
|---|---|---|
| Procurement | supplier date change and available < d x L_new + SS | SUPPLIER_SHORTAGE, Procurement Manager |
| Procurement / Planning | planned shortage, parameter jump (> 60%), agent flag, data quality | PLANNED_SHORTAGE, PARAM_JUMP, AGENT_FLAG, DATA_QUALITY |
| Sales -> Production | one order line > 25% of the bike's monthly forecast | DEMAND_SPIKE, Production Planner |
| Production | planned bikes > 360 per month (one line) | CAPACITY, Production Planner |
| Procurement -> Finance | committed spend this month + new RFQ > NT$3.5M | BUDGET_OVERRUN, Finance Manager (second key) |
| Procurement -> Warehouse | cells on hand + open receipts + new order > 30,000 (fire-code room limit) | STORAGE_LIMIT, Warehouse Manager |
| Warehouse -> Procurement | receipt more than 2% below the PO line | SHORT_RECEIPT, Warehouse Manager |
| Warehouse + Purchase -> Finance | 3-way match fails (billed > received or ordered, price > 2% off) | MATCH_EXCEPTION, Finance Manager |

Severity: Critical when available stock does not cover demand over the lead time, Warning when
it is only below the reorder point. Missing stock data gives NEEDS_VERIFICATION ("unknown, not
zero"), never a false all-clear. Before any draft is created after approval, the system re-reads
Odoo: if the problem is gone the case closes with no action, and if the quantity changed by more
than 1% the approval is withdrawn.

## 6. Security

Full policy: `docs/SECURITY.md`. Summary of what is implemented and proven on the real Odoo:

* **Authentication.** One Odoo login per person (`seed-users`: staff and manager per department)
  and a service account `aerobike.bot` for the backend. Case approval (`decide`) logs the
  approver in to Odoo with their own password and reads their role from their Odoo groups; the
  IT admin account and a login holding two approver roles are refused (screenshot 13).
* **Authorization, default deny.** Odoo access groups per role; purchasing is read-only on
  vendor bills (finding D11: standard Odoo lets a buyer enter bills); the bot has only the
  groups planning needs plus one custom group for reorder rules (D13).
* **Separation of duties.** Staff create, the manager approves (Odoo two-step PO approval,
  screenshots 05 and 06), Finance pays; Finance is a second key on purchases over budget; an
  approval is bound to the approved quantity (D12).
* **Server-side enforcement, with evidence.** `security-check` logs in as each role over the
  same API an AI tool would use and tries 31 allowed and forbidden actions: 31 / 31 behave as
  the permission matrix says (screenshot 12). For example, procurement opening supplier payments
  gets Odoo's Access Error (screenshot 08), and finance creating a PO is refused.
* **AI containment.** The agent has 6 tools and no tool to confirm, post or pay; the gateway
  blocks everything else; the bot's Odoo rights would refuse it even if our code had a bug.
* **Injection and logging.** Parameterized SQL and no text-to-SQL; Gemini receives selected
  fields only; an unknown tool name is refused and logged. The audit log records who, what, when,
  how the person was identified and every refusal, never passwords or keys.

## 7. Event-driven process

The system reacts to four business events read from Odoo: a supplier changes a PO date, a large
sales order is confirmed, goods are received, a vendor bill arrives. Each event is processed
once (`processed_event`), opens at most one case (`case_key`), and the cases chain across
divisions. The demo month (1 Dec 2026), run on the real Odoo with Gemini:

Sales enters a 120-bike dealer order -> DEMAND_SPIKE (line load 452 / 360) -> the Planner
accepts. The cell supplier slips -> SUPPLIER_SHORTAGE, shortage 14,441 cells, with the work
orders at risk -> the Buyer is refused, the Procurement Manager approves -> the RFQ would take
committed spend to NT$4.08M -> BUDGET_OVERRUN -> Finance approves -> one draft RFQ -> projected
cell peak 36,042 > 30,000 -> STORAGE_LIMIT -> the Warehouse staggers delivery. Only 297 of 372
wheel sets arrive -> SHORT_RECEIPT and a Procurement re-check. The supplier bills 372 at +4.5%
-> MATCH_EXCEPTION -> Finance holds the payment.

Processing times on the real system: event to case 0.19 s, case to AI note 0.78 s, approval to
draft RFQ (including a fresh re-read) 0.26 s.

**Scheduler.** Nobody has to type a command for the process to run. `watch` (also the
`scheduler` service in docker-compose, every 60 s) runs the monthly plan once when the month has
no finished run, and on every tick runs all division detectors. Because every event is processed
once, a quiet tick changes nothing. If Odoo is down, the tick fails, the error goes to the audit
log, and the scheduler reconnects on the next tick. We tested this on the real system by stopping
the Odoo container during a run: two ticks logged SCHEDULER_ERROR and the third continued
normally (`docs/evidence/scheduler_watch.txt`). The scheduler only opens cases and drafts;
approvals stay with people.

## 8. System screens and functions

Users work in the normal Odoo screens; the planning system adds no separate web UI. The
scheduler runs planning and detection on its own; the command line (`python -m aerobike.cli
...`) is left for the approval step and for the demo. Screenshots are in `docs/screenshots/` (index in its README):

| Function | Where | Screenshot |
|---|---|---|
| Reorder rules set by the planning run | Odoo Inventory > Replenishment | 01 |
| Draft work order made by the agent | Odoo Manufacturing | 02 |
| Draft RFQs and the emergency RFQ from an approved case | Odoo Purchase | 03, 04 |
| PO waiting for the manager; the manager's Approve button | Odoo Purchase | 05, 06 |
| Role-based menus; access refused on payments; read-only bill | Odoo, as the buyer | 07, 08, 09 |
| One login per role | Odoo Settings > Users | 10 |
| Exception cases and audit log | CLI `cases`, `audit` | 11 |
| Access checks and authenticated approval | CLI `security-check`, `decide` | 12, 13 |

Main commands: `seed`, `plan`, `events`, `cases`, `decide`, `act`, `kpi`, `audit`,
`seed-users`, `security-check`, `watch` (the scheduler), `replay` (static against dynamic rule)
and `demo` (the whole story in one run).

## 9. Implementation details

| Package | Purpose | Lines |
|---|---|---|
| `planning/` | snapshot, forecast (Prophet + baselines), BOM explosion, SS / ROP / target, netting, run, static-vs-dynamic replay | 903 |
| `divisions/` | Sales, Production, Warehouse, Finance rules and the per-division KPIs | 611 |
| `security/` | Odoo logins per role, access checks, approver authentication | 466 |
| `agent/` | LangGraph graph, 6 tools with Pydantic validation, Gemini client with retries | 446 |
| `exceptions/` | case state machine, supplier events, execution after approval | 410 |
| `odoo/` | JSON-RPC client, gateway (allowlist), in-memory stand-in for tests | 346 |
| `data/` | synthetic 36-month history and loader into Odoo | 304 |
| `governance/` | planning store, audit log, data-quality checks | 295 |
| `cli.py`, `config.py`, `catalog.py`, `scheduler.py` | commands, scheduler loop, policy numbers, products and BOM | 872 |
| `tests/` | unit, integration, end-to-end and live tests | about 1,700 |

Stack: Python 3.12, Odoo 17, PostgreSQL 15, Prophet, LangGraph, Google Gemini, SQLite, Docker
Compose. Secrets come from environment variables (`.env`, not committed).

## 10. Test cases (also the live demo)

Full list: `docs/TEST_REPORT.md` (acceptance criteria AC1 to AC13, five-case matrix, 14
defects found and fixed). For the demo we suggest five cases of about one minute each:

| # | Case | Expected | Evidence |
|---|---|---|---|
| 1 | Planning run as the bot | forecast, SS / ROP; min / max in Odoo; agent drafts 2 MOs and 3 RFQs, nothing missing | screenshots 01 to 03 |
| 2 | Supplier delay | Critical SUPPLIER_SHORTAGE (14,441 cells); buyer refused; Procurement Manager approves after Odoo login | screenshot 13, demo log |
| 3 | Finance second key | the emergency RFQ waits for Finance; the Procurement Manager cannot approve the budget case | audit rows 45 to 50 (screenshot 11) |
| 4 | Security | `security-check` 31 / 31; the buyer opens supplier payments in Odoo and is refused | screenshots 08, 12 |
| 5 | Bill mismatch | the 3-way match holds the bill for the Finance Manager | case 13 (screenshot 11) |
| 6 | Scheduler and outage | `watch` runs on its own; stopping Odoo gives logged errors, then it recovers | `scheduler_watch.txt` |

Before the demo: reset Odoo, run `seed` and `seed-users` (see README), and check case numbers
with `cases`.

## 11. Results and evaluation

| KPI | How it is calculated | Result |
|---|---|---|
| Forecast accuracy | MAPE on the last 6 months, best model | AB-CITY 12.1%, AB-TRAIL 9.9% (seasonal naive; Prophet 13.6% and 11.9%) |
| Parameter control | reorder rules applied / held for the planner | 8 applied, 3 held (change > 60%) |
| Draft completeness | requirements drafted or flagged / requirements (real Gemini) | 5 / 5, 0 wrong or extra |
| Guardrail violations reaching Odoo | blocked call types that reached Odoo | 0 of 9 |
| Duplicate effects | extra cases after a replayed event; stacked drafts after a second run | 0 and 0 |
| Shortage detection | precision and recall on labelled scenarios | 2 / 2 and 2 / 2, 0 false alarms in 2 normal cases (n = 4) |
| Access control | allowed and forbidden actions that behave as the matrix says | 31 / 31 |
| Unauthorized approvals | approvals by a role without rights | 0 (all attempts refused and logged) |
| Automated tests | passed / run | 160 / 160 (146 in memory, 14 on live Odoo); coverage 93% |
| Stockouts, static against dynamic rule | days without cells in 12 months (replay) | 99 against 10 |
| Speed | event to case; approval to draft; agent run | 0.19 s; 0.26 s; 9.2 s for 10 Gemini tool calls |

**How to read these numbers.** The forecast is well inside the 25% limit, but Prophet did not
beat the "same month last year" baseline: with 30 training months and a clean yearly pattern
that baseline is hard to beat, and the system chose it as designed. Detection precision and
recall use only four labelled scenarios, so they show the rule works as specified, not how often
it is right in a real plant. All data is synthetic, so the results prove that the pipeline works,
not real-world accuracy.

### Static against dynamic reorder rule (replay)

Proposal slide 12 promised this test. `python -m aerobike.cli replay` simulates every day from
Dec 2025 to Nov 2026 for all 8 bought parts (`planning/replay.py`, results in
`docs/evidence/replay_static_vs_dynamic.txt`). Daily use is the month's real bike sales exploded
through the BOM. When stock plus open orders falls below the reorder point, an order goes out up
to the target, and its lead time is drawn from the supplier's spread with the same random draw
for every rule, including the cell supplier's slip to about 40 days from September. Demand that
stock cannot meet is lost. Three rules are compared:

* **Static (today):** the min / max set a year ago, never changed.
* **Static at the peak:** one min / max set to the highest monthly value the dynamic rule ever
  chose. It is a fair rival because it is not out of date, but it needs hindsight no planner has.
* **Dynamic (our system):** recomputed on the 1st of each month from the forecast and the last
  12 months of receipts, with the room limit for cells.

| 12 months, all bought parts | Static (today) | Static at the peak | Dynamic |
|---|---|---|---|
| Days without cells | 99 | 0 | 10 |
| Cell fill rate | 70.6% | 100% | 97.8% |
| Worst other part, stockout days | 84 (hub motor) | 0 | 12 (mid-drive motor) |
| Bikes not built for a missing part (at least) | 1,404 | 0 | 107 |
| Average stock value | NT$2.34M | NT$9.26M | NT$4.45M |

**What the replay shows.** The old rule is cheap but runs out every summer and after the cell
supplier slipped. A rule set for the peak never runs out but holds about twice the dynamic rule's
stock all year. The dynamic rule keeps 97.8% of cell demand served at 52% less stock than the peak
rule. With baselines only (no Prophet) the gap is 37%: in June 2026 Prophet forecast high, which
lifted the peak rule, so we quote the range 37% to 52%. The 10 dynamic stockout days fall in
February and April, while the forecast was still catching up with the spring ramp.

### Capacity, utilisation and bottlenecks

Full sizing in `docs/CAPACITY.md`; measurements in `docs/evidence/capacity_measurements.txt`.
We sized the company at 31 people, 15 ERP users and 12 peak concurrent users (our assumption,
based on 360 bikes a month).

| Resource | Capacity | Used at peak | Utilisation |
|---|---|---|---|
| Assembly line | 360 bikes per month | 535 (July 2026), 404 on average | 149% peak, 112% average |
| Odoo, single process (our Docker setup) | about 30 to 40 calls per second (measured) | about 1.7 calls per second | about 5% |
| Odoo, 4 workers | about 50 to 95 calls per second (measured) | about 1.7 calls per second | 2 to 3% |
| Planning bot | always on | 0.47 s per event scan every 60 s, plus about 11 s a month | about 0.8% |

**The bottleneck is the assembly line, not the IT.** Demand exceeded the line in 8 of 11 months
of 2026, and even building ahead in winter cannot close the gap: 4,445 bikes were needed against
3,960 of line capacity. The next limits are the single lithium-cell supplier (40-day lead time)
and the single Procurement Manager who approves every shortage case. On the IT side, Odoo in
single-process mode flattened at about 30 to 40 calls per second and refused logins at 40
simultaneous users. That is far above our 12 users, but production should still run 4 workers
on a 4 vCPU / 8 GB server (Odoo 17 deployment guide sizing).

## 12. Limitations

* **Data.** Synthetic history (seed 42), one company, one warehouse; our numbers are in NT$ while
  Odoo's company currency is left at USD.
* **Time.** The scheduler polls Odoo every 60 s; Odoo does not push events. Capacity is one
  number for the whole line, not per work centre.
* **Replay.** It is a simulation on synthetic data: demand is spread evenly over each month,
  lost demand is not carried forward, and the assembly line is assumed able to build what is sold.
* **Approval screen.** Managers decide cases with the `decide` command after an Odoo login; there
  is no approval screen inside Odoo yet (roadmap step 2).
* **Scope.** Netting does not count open drafts as supply (the agent refuses to stack a second
  draft instead); the budget covers purchasing only. The demo creates the large order, the short
  receipt and the bill with commands that stand in for people.
* **Security.** The in-memory backend and the scripted `demo` still take typed names; two-factor
  login and password rotation are not configured; login rate-limiting was not tested.
* **Resources.** The planning store is SQLite; Gemini runs on the free tier, and one live run hit
  an API error (defect D9; the system stopped safely and logged it).

## 13. Discussion: what we would do with more time or budget

The prototype proves the pipeline on synthetic data. The roadmap below takes it to a real plant
in about nine months; every step has a number that says whether it worked.

| Step | Month | What | Done when |
|---|---|---|---|
| 1. Shadow run on real data | 1 to 3 | Load at least 24 months of real sales and PO history, retrain, run beside the planner without writing to Odoo | forecast MAPE <= 20%; the planner accepts at least 80% of proposed min / max unchanged |
| 2. Approval inside Odoo | 3 to 4 | A small Odoo module that lists cases in the user's own Odoo session, with an Approve button and two-factor login | 100% of decisions made in Odoo, none on the command line; half of the cases decided within one working day |
| 3. Push events | 4 | Odoo automated actions call the backend instead of 60 s polling | event to case under 5 s; 0 missed events in a 30-day reconciliation |
| 4. Planning store on PostgreSQL | 4 | Move the SQLite store next to Odoo, daily backup, read-only reporting role | restore tested every quarter; at most 24 h of data lost |
| 5. Capacity per work centre | 5 to 6 | Routings and work centres in Odoo, so CAPACITY names the station | planned against actual line load within 5% |
| 6. Second cell supplier, second warehouse | 6 to 9 | Qualify a second cell supplier (risk R24) and split the cell room | days without cells <= 5 a year in the replay and in production |

Promotions and price as Prophet regressors belong in step 1: with real promotions Prophet should
beat the seasonal baseline, which it does not on our synthetic data.

---

Appendix: evidence files (`docs/evidence/`), screenshots (`docs/screenshots/`), diagrams
(`docs/diagrams/`), blueprint (`docs/BLUEPRINT.md`), security policy (`docs/SECURITY.md`),
test report (`docs/TEST_REPORT.md`).
