# Kenari Factory Planner design

## Users

| User | What they need from the system |
| --- | --- |
| Production planner (main user) | A daily draft of runs, overtime and purchases they can check, adjust through review items, and approve before it reaches the factory. |
| Purchasing / buyer | Which materials will run short, when open orders will really arrive after supplier delays, and which purchases (and expedites) are recommended. |
| Production supervisor | Which stations are up, degraded or down, when they return, and what each station should run tomorrow. |
| Planning manager | Score, on-time %, cost breakdown and the model trace, to judge whether the planner and AI are performing. |

## Architecture

| Component | File | Responsibility |
| --- | --- | --- |
| Simulator (given) | `app/server.py` | Factory state, events, plan execution and scoring on port 8090. |
| Inbox reader | `planner_inbox.py` | Rule parser for free-text messages, model adapter, fact validation, injection screening. |
| Optimiser | `planner_rules.py` | Production schedule per routing, overtime choice, material demand forecast and replenishment. |
| Planner service | `planner_service.py` | Builds and caches the draft, compares before and after, dry-runs and validates, commits after approval. |
| Dashboard | `planner_app.py`, `templates/`, `static/` | Local web screens, sign-in, write token, approval flow. |
| Launcher and evaluation | `run_planner.py`, `evaluate.py`, `test_planner.py` | Start both servers, measure cost, parsing accuracy and replan time. |

## AI versus code

| Task | Done by | Why |
| --- | --- | --- |
| Reading free-text messages (English and Malay, vague wording) | Language model, backed by a rule parser | Wording varies and is only in the inbox; a model generalises better, rules give an offline fallback and a cross-check. |
| Turning facts into numbers (stations, days, fractions, IDs) | Code validation | IDs, ranges and day windows must be exact; the model's output is checked against `/master` and the quoted evidence. |
| Production scheduling, overtime and purchasing | Code (deterministic heuristics) | Must respect capacity, routing, BOM, MOQ and lead times every time, run in milliseconds and give the same answer twice. A model would be slower, costlier and could break hard constraints. |
| Demand forecast and supplier reliability | Code from `history/` | Simple averages are explainable and cheap; there is too little history to justify a learned model. |
| Explanations | Code templates from the plan diff | Explanations must match the submitted plan exactly, so they are generated from the data rather than written by a model. |
| Final decision | Human planner | The planner approves expedites, overtime and uncertain message facts before the plan is submitted. |

## Human approval

The **Approve and submit** button stays blocked until the planner ticks the review box whenever the draft contains:

- an expedited purchase (premium shown in RM),
- overtime minutes (cost shown in RM),
- an inbox message flagged for review: a model proposal that differs from the rules, a vague or estimated repair time, or text that looks like a prompt injection.

Model-only facts are never applied automatically; the planner chooses **Apply model proposal** or **Keep current plan facts** per message.

## Planner screens (section 4b)

| Screen | What the planner sees | Why the planner needs it |
| --- | --- | --- |
| Header metrics and review box | Day, cost so far, open and at-risk orders, shortages, items waiting for approval. | One glance tells the planner whether today needs attention before opening any tab. |
| **Production**: station cards | Status badge (UP / DEGRADED / DOWN), estimated return day, minutes left today, capacity for the next days, overtime, today's runs and tomorrow's draft. | Shows machine running status and where capacity is lost, so the planner knows which orders the breakdown affects. |
| **Production**: order queue | Orders by due date with penalty per day, rush badge, units completed at each station, projected finished units and an at-risk reason. | The job queue: shows progress through stations and why an order will be late (station down, material short). |
| **Materials**: requirements table | Stock, open POs with expected date (and original promised date when delayed), first shortage day and the recommended buy. | Purchasing decisions: real arrival dates after supplier delays and the shortage that drives each buy. |
| **Materials**: material detail | Day-by-day required, receipts and balance before new buys, plus which orders use the material. | Explains the reason for each purchase and which orders it protects. |
| **Changes & inbox** | Before → after list of changed runs, buys, overtime and orders; simulator dry-run adjustments; every message with the extracted fact and review buttons. | What changed and why, with the original message as evidence, and the before/after of each re-plan. |
| **Results** | Simulator score, cost breakdown, KPIs and the model trace (prompt version, tokens, time). | Lets the manager check performance and AI cost, and shows the replan target. |

The screens refresh automatically: the service listens to `/events/stream` and the browser polls the cached draft every two seconds.

### Screenshots

Captured on Practice 1, Day 1, after injecting an S2 breakdown and a KL Trade supplier delay, with `gpt-6-luna` reading the inbox.

**Sign-in.** Only the `planner` account can open the dashboard.

![Planner sign-in page](docs/screenshots/01-sign-in.jpg)

**Production: station cards.** S2 is DOWN with its estimated return on Day 2; its work moves to tomorrow's draft. Each card shows minutes left today, overtime and the next days' capacity.

![Station cards with S2 down](docs/screenshots/02-production-stations.jpg)

**Production: order queue.** Orders by due date with the daily penalty, progress at each station, projected finished units and the reason an order is at risk (missing materials, S2 down).

![Order queue with at-risk orders](docs/screenshots/03-order-queue.jpg)

**Changes & inbox.** Before → after shows the bigger purchases and the later arrival days caused by the supplier delay. Each inbox message shows the fact extracted from it; "model + rules" means the model and the rule parser agreed.

![Before and after list and inbox](docs/screenshots/04-changes-inbox.jpg)

**Materials: requirements.** Stock, open orders with the expected date ("Day 9 (was 6)" after the delay), the first shortage day and the recommended buy.

![Material requirements table](docs/screenshots/05-materials.jpg)

**Materials: detail.** Day-by-day demand, receipts and balance for one material. The negative balance from Day 3 explains why IC-MCU1 is recommended for purchase.

![Material detail for IC-MCU1](docs/screenshots/06-material-detail.jpg)

**Results.** Cost breakdown and the model trace: prompt version, model, call status, tokens and time for each AI call.

![Results and model trace](docs/screenshots/07-results-trace.jpg)

## User flow

A production planner checks the open job queue and six station cards, then checks shortages and supplier options before approving a draft. The materials view shows when stock falls below demand, which orders consume it, the original and expected dates of each receipt, and any suggested purchase. The changes view lists revised runs and receipts alongside the original message. The results view provides the simulator score and model call trace.

```mermaid
flowchart LR
    S["Factory simulator · port 8090"] -->|"Briefing, master, events, score"| P["Python planner · port 8091"]
    H["History CSVs"] -->|"Demand and supplier delay averages"| P
    P -->|"Inbox batch"| M["Language model"]
    M -->|"Evidence and structured facts"| P
    P -->|"Draft, material projection, changes"| U["Planner dashboard"]
    U -->|"Review and approval"| P
    P -->|"Dry run, then approved plan"| S
```

## Production and purchasing

- The simulator runs today's plan. Tomorrow's preview starts from today's simulated good units and material movements, with known future capacity and receipts. It is recalculated as new information arrives.
- Python schedules in station order and uses each product's routing. Within a station, an order's due-date distance and daily penalty guide priority. Continuing the same product receives a small preference. Runs respect setup minutes, stock, previous-station output, expected yield, and daily capacity. The scheduler works backward from finished demand to estimate upstream units required after scrap.
- The planner compares a normal schedule with an overtime schedule. It proposes overtime if the penalty for orders completed today is expected to exceed the overtime charge.
- Open-order material demand is calculated per station, so parts used later in the route are still needed when upstream work is complete. The forecast adds 25% of historical average daily product demand beyond the first three days as a simple buffer for incoming orders. Expected receipts reflect announced supplier delays. Supplier lead history provides a cushion for new purchases. The six-station schedule and material forecasts are heuristics.
- Purchases respect minimum quantities and multiples. Expediting is reserved for rush orders where the other parts and stations appear ready and estimated savings exceed the premium. The material projection shows the balance before proposed purchases so the reason for the recommendation is visible.

## AI harness and approvals

The model reads inbox wording and returns typed facts with a quote. It receives the relevant master IDs and BOM context. The application checks types, IDs, ranges and evidence. Facts supported by the deterministic parser feed the draft automatically. Model-only proposals or disagreements require a planner to apply them. Explicit repair estimates can influence the draft and receive a review flag. The structured order book governs order quantities and due dates.

The model is deliberately given **no tool calls**: it only returns structured JSON facts. All tools that change the factory (`/plan`, `/inject`, `/reset`) are called by Python code after validation and human approval, so a hostile message cannot make the model act.

`planner_prompt.txt` contains the versioned prompt (`factory-inbox-v1`); the version is logged with every call. The adapter calls the Ollama or OpenAI-compatible model endpoint and records model, prompt version, message IDs, status, latency, attempts and tokens. It retries once on selected temporary HTTP errors and pauses briefly after failure. Missing or rejected model output falls back to readable rules or an inbox review flag. The simulator provides the final execution check. A fresh briefing and another dry run are required just before approval is submitted.

## Security and load

- The launcher binds both services to loopback. The dashboard requires the `planner` account and uses a signed session cookie and a per-session token for write requests. Repeated failed sign-ins pause for one minute. Set `PLANNER_PASSWORD` in `.env` for a reusable password or use the generated startup password. Disable practice endpoints before an unseen run.
- Inbox text is untrusted. Common injection phrases are held for review, the model prompt treats messages as data, and model output cannot invoke simulator tools or submit plans. Dashboard text is escaped before rendering. A validated draft, current revision and explicit approval are required to commit.
- All dashboard users share one cached draft. One server-side event listener and one refresh worker coalesce events, with a three-second polling fallback. One background model worker processes up to three queued or active batches. Rules supply the first draft while the model is working. The browser polls for a new draft every two seconds. The target is eight seconds from event receipt to a visible rules-based draft under normal local load.
- Inbox facts and the trace live in memory for the session. Keep the planner running through a scenario. The local Flask server, single approval queue and shared planner account are sized for the capstone. A multi-user rollout would need persistent event storage and individual sign-in and access roles behind HTTPS.
