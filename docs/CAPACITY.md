# Capacity, utilisation and bottlenecks

Aerobike Smart MRP, Track C. This document answers four questions: how big the company is, how
often each part of the system is used, how much of each resource is used, and where the
bottleneck is. Measured numbers come from `docs/evidence/capacity_measurements.txt`
(2026-12-15, real Odoo 17 in Docker, scripts in `tools/capacity/`). Numbers marked
*assumption* are our sizing of the fictional company and are explained where they appear.

## 1. Company scale

| Item | Value | Source |
|---|---|---|
| Output | 18 bikes per day x 20 days = 360 bikes per month on one shared assembly line | `ASSEMBLY_CAPACITY_PER_MONTH` in `aerobike/config.py` |
| Demand 2026 (Jan to Nov) | 4,445 bikes, average 404 per month, peak 535 in July | Odoo sale orders (evidence file) |
| Demand growth | about 1% per month (12.7% per year) | data generator |
| Items planned | 2 bikes, 1 battery pack, 8 bought parts, 5 suppliers | `aerobike/catalog.py` |
| Data after 3 years | 289 sale orders, 292 purchase orders, 659 stock moves; database 57 MB | Odoo database |

People, ERP users and computers (*assumption*, sized from the volume above):

| Department | People | ERP users | Computers | Peak concurrent users |
|---|---|---|---|---|
| Sales (dealers + online store) | 3 | 3 | 3 laptops | 2 |
| Purchasing (2 buyers, 1 Procurement Manager) | 3 | 3 | 3 laptops | 3 |
| Production office (planner, line lead) | 2 | 2 | 1 PC + 1 line terminal | 2 |
| Warehouse | 3 | 2 | 2 shared tablets / scanners | 2 |
| Finance | 2 | 2 | 2 PCs | 1 |
| IT / data steward | 1 | 1 | 1 PC | 1 |
| Management | 2 | 2 | 2 laptops | 1 |
| Assembly, battery pack and QC workers | 15 | 0 (use the line terminal) | none | 0 |
| **Total** | **31** | **15** | **13 PCs / laptops, 2 tablets, 1 terminal** | **12** |

Plus two system users that are not people: `aerobike.bot` (planning backend) and Gemini (through
the bot only).

## 2. How often the system is used

| Activity | Frequency | Cost per run (measured) | Load on Odoo |
|---|---|---|---|
| Monthly planning (`plan`) | 1 per month | 1.65 s warm, 14 Odoo calls; about 9 s cold (Prophet start-up about 3 s) | negligible |
| AI agent drafts orders | 1 per month, after `plan` | 9.2 s for 10 Gemini tool calls (final report, section 11) | about 10 calls |
| Event scan (`events`), all divisions | every 60 s by the scheduler (`watch`) = 1,440 per day | 0.47 s, 6 Odoo calls | about 0.1 calls per second |
| Case decisions by people | a few per week; more in May to July | one login + one decision | negligible |
| Human work in Odoo (orders, receipts, bills) | all working day | *assumption:* one screen per 30 s, about 4 calls per screen | about 0.13 calls per second per active user |

Peak load: 12 active users x 0.13 + the bot (0.1) is about **1.7 calls per second**.

## 3. Capacity and utilisation

### 3.1 Odoo server (measured)

Same read query repeated by N simultaneous users. Two runs; ranges show both.

| Concurrent users | Single process (today's Docker setup) | 4 workers |
|---|---|---|
| 1 | 16 to 20 calls/s, median 28 to 46 ms | (warm-up) |
| 10 | 29 to 40 calls/s, p95 330 to 470 ms | 52 to 94 calls/s, p95 97 to 198 ms |
| 20 | 28 to 41 calls/s, p95 0.63 to 0.93 s | 59 to 96 calls/s, p95 0.16 to 0.36 s |
| 40 | 26 to 41 calls/s, p95 0.9 to 1.4 s, **11 to 12 of 40 logins failed** | 31 calls/s, p95 1.7 s, no failures |

Client and server ran on the same laptop, so these are lower bounds.

### 3.2 Utilisation summary

| Resource | Capacity | Used at peak | Utilisation |
|---|---|---|---|
| **Assembly line** | 360 bikes per month | 535 (July 2026); 404 on average | **149% peak, 112% average** |
| Lithium cell supply (one supplier) | lead time about 40 days since Sep 2026 | 21,400 cells in July 2026 (535 x 40) | single source, no spare |
| Procurement Manager approvals | 1 person | every shortage and budget case | no deputy |
| Odoo, single process | about 30 to 40 calls per second | about 1.7 calls per second | about 5% |
| Odoo, 4 workers | about 50 to 95 calls per second | about 1.7 calls per second | 2 to 3% |
| Server memory (Docker limit 7.6 GB) | 7.6 GB | Odoo 268 to 280 MiB + PostgreSQL 81 MiB at idle; 4-worker Odoo 524 MiB | about 5 to 8% |
| Database storage | any SSD | 57 MB for 3 years | trivial |
| Planning bot | always on | 0.47 s every 60 s + about 11 s a month | about 0.8% |

Assembly line by month in 2026 (demand / 360):

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|---|---|---|---|---|
| 234 (65%) | 297 (83%) | 398 (111%) | 396 (110%) | 445 (124%) | 520 (144%) | 535 (149%) | 485 (135%) | 450 (125%) | 370 (103%) | 315 (88%) |

## 4. Bottlenecks, ranked

1. **Assembly line (business bottleneck).** Demand is above 360 in 8 of 11 months (March to
   October 2026). Building ahead in the slow months is not enough either: January to November
   needs 4,445 bikes, while the line can make 3,960. With 12.7% growth a year, the 2027 peak
   will be about 600 bikes a month.
   - The system already detects this: the Production CAPACITY rule opens a case when planned
     bikes exceed 360.
   - Business fix: overtime or a second shift from March to October (about 30 bikes a day covers
     the 2027 peak), plus building ahead from November to February.
   - Honest note: our synthetic sales history is above the stated line capacity, so either the
     line already works overtime or 360 is too low. The planner must keep
     `ASSEMBLY_CAPACITY_PER_MONTH` equal to what the line really makes.
2. **Lithium cells (supply bottleneck).** One supplier, lead time up from 30 to about 40 days,
   40 cells per bike. Every extra bike in the peak needs 40 more cells ordered 40 days earlier.
   Fix: qualify a second supplier (risk R24) and keep the higher safety stock the system
   computes from the real lead time.
3. **One approver (people bottleneck).** Every shortage and budget case waits for the
   Procurement Manager. In peak season a case can sit while that person is away. Fix: a named
   deputy with the same Odoo group, and a time limit after which the case escalates.
4. **Odoo in single-process mode (IT, not a bottleneck today).** The Docker setup uses the
   default single process, which Odoo's documentation describes as meant for development. We
   measured it flatten at about 30 to 40 calls per second and refuse logins at 40 simultaneous
   users. At 12 concurrent users (about 1.7 calls per second) it is not the limit, but
   production should run multiprocessing.
5. **External AI (availability, not speed).** The Gemini agent run takes about 9 seconds once a month. The
   risk is an outage or quota limit (defect D9): the agent retries up to 3 times, and if Gemini
   is still down, nothing is drafted and the rest of planning still works.

## 5. Recommended production setup

Sizing rule from the Odoo 17 deployment guide (*Builtin server* section): workers = 2 x CPU + 1
at most; one worker serves about 6 concurrent users; RAM = workers x (0.8 x 150 MB + 0.2 x 1 GB).

| Component | Recommendation | Why |
|---|---|---|
| Servers | 1 server: 4 vCPU, 8 GB RAM, 100 GB SSD. Runs Odoo, PostgreSQL and the planning backend | 12 users / 6 = 2 workers needed; 4 gives room for growth and heavy reports |
| Odoo | `--workers=4 --max-cron-threads=1` (4 CPU allows up to 9) | measured 1.8 to 2.4x the throughput of single process at 10 to 20 users |
| Odoo memory | about 1.3 GB (4 workers x 325 MB) + PostgreSQL 1 to 2 GB | Odoo guide formula |
| Backup | daily `pg_dump` + filestore copy to a second location | one server is a single point of failure |
| Scheduler | `watch` (docker-compose `scheduler`): `plan` once a month, `events` every 60 s | matches section 2 |
| Network | internet access for the Gemini API only from the backend | AI is called only through the bot |
| Computers | 13 PCs / laptops, 2 warehouse tablets, 1 line terminal | section 1 |

With this setup the ERP server runs at a few percent of its capacity. The limits that matter
for Aerobike are the assembly line, the cell supplier and the single approver, not the IT.
