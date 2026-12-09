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
| Simulator (given) | `simulator/app/server.py` | Factory state, events, plan execution and scoring on port 8090. |
| Inbox graph (LangGraph) | `backend/planner_graph.py` | The message-reading workflow as a LangGraph `StateGraph`: screen → rules → model (optional) → cross-check. |
| Inbox reader (LangChain) | `backend/planner_inbox.py` | Rule parser, fact validation, injection screening, and the model call through a LangChain prompt and chat model (`ChatOpenAI`, or a small payload model for local Ollama and tests). |
| Optimiser | `backend/planner_rules.py` | Production schedule per routing, overtime choice, material demand forecast and replenishment. |
| Planner service | `backend/planner_service.py` | Builds and caches the draft, compares before and after, dry-runs and validates, commits after approval. |
| Dashboard | `frontend/app/`, `backend/planner_app.py`, `backend/templates/login.html` | Nuxt planning screens and Flask sign-in, access checks and approval routes. |
| Launcher and evaluation | `run_planner.py`, `evaluation/evaluate.py`, `tests/test_planner.py` | Start both servers, measure cost, parsing accuracy and replan time. |

## AI versus code

| Task | Done by | Why |
| --- | --- | --- |
| Reading free-text messages (English and Malay, vague wording) | Language model, backed by a rule parser | Wording varies and is only in the inbox; a model generalises better, rules give an offline fallback and a cross-check. |
| Turning facts into numbers (stations, days, fractions, IDs) | Code validation | IDs, ranges and day windows must be exact; the model's output is checked against `/master` and the quoted evidence. |
| Production scheduling, overtime and purchasing | Code (deterministic heuristics) | Must respect capacity, routing, BOM, MOQ and lead times every time, run in milliseconds and give the same answer twice. A model would be slower, costlier and could break hard constraints. |
| Demand forecast and supplier reliability | Code from `simulator/history/` | Simple averages are explainable and cheap; there is too little history to justify a learned model. |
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
| **Production** station list and selected shift | Status, minutes left today, estimated return day, future capacity, overtime, today's runs and tomorrow's draft. | Shows where capacity is lost and which orders the breakdown affects. |
| **Production**: order queue | Orders by due date with penalty per day, rush badge, units completed at each station, projected finished units and an at-risk reason. | The job queue: shows progress through stations and why an order will be late (station down, material short). |
| **Materials**: requirements table | Stock, open POs with expected date (and original promised date when delayed), first shortage day and the recommended buy. | Purchasing decisions: real arrival dates after supplier delays and the shortage that drives each buy. |
| **Materials**: material detail | Day-by-day required, receipts and balance before new buys, plus which orders use the material. | Explains the reason for each purchase and which orders it protects. |
| **Changes & inbox** | Before → after list of changed runs, buys, overtime and orders; simulator dry-run adjustments; every message with the extracted fact and review buttons. | What changed and why, with the original message as evidence, and the before/after of each re-plan. |
| **Results** | Simulator score, cost breakdown, KPIs and the model trace (prompt version, tokens, time). | Lets the manager check performance and AI cost, and shows the replan target. |

The screens refresh automatically: the service listens to `/events/stream` and the browser polls the cached draft every two seconds.

### Screenshots

Captured in the six-day custom scenario using the deterministic inbox rules.

**Sign-in.** Both accounts can open the dashboard. Only Planner/Admin can change the plan.

![Sign-in page with account selection](screenshots/nuxt-sign-in.jpg)

**Production.** The station list sits beside the selected station's runs. The order queue is below.

![Production station list and queue](screenshots/nuxt-production.jpg)

**Changes & inbox.** The original breakdown message and the extracted capacity estimate appear next to the impact table.

![Changes and inbox after an S2 breakdown](screenshots/nuxt-changes.jpg)

**Materials.** The delayed receipt and expandable inventory forecast for IC-MCU1 show when stock falls below demand.

![Material requirements and expanded IC-MCU1 forecast](screenshots/nuxt-materials.jpg)

## User flow

A production planner checks the open job queue and station list, then checks shortages and supplier options before approving a draft. The materials view shows when stock falls below demand, which orders consume it, the original and expected dates of each receipt, and any suggested purchase. The changes view lists revised runs and receipts alongside the original message. The results view provides the simulator score and model call trace.

```mermaid
flowchart TD
    A["Planner/Admin · can approve"] --> L["Sign-in · password or access token"]
    V["User · view-only"] --> L
    Q[".env · credentials and model secrets"] --> F
    L --> F
    W["WhatsApp, email and alerts"] -->|"Scenario messages"| S["Factory simulator · port 8090"]
    H["History CSVs"] -->|"Demand and supplier delays"| P

    subgraph APP["Planner app · port 8091"]
        F["Flask API · session and role checks"] <-->|"Requests and planner views"| U["Nuxt frontend · planner screens"]
        subgraph G["LangGraph inbox workflow"]
            X["Screen messages"] --> R["Rules and validation"] -->|"Model available"| M["AI · LangChain / gpt-6-luna"]
            R -->|"Rules only"| C["Cross-check and flag"]
            M -->|"Facts and evidence"| C
        end
        C -->|"Checked facts and review flags"| P["Python · production planning and purchasing"]
        P -->|"Draft, projections and changes"| F
        F -->|"Planner/Admin reviews and approves"| B["Human approval gate · flags require confirmation"]
        B -->|"Explicit approval"| D["Python · revalidate draft and dry-run"]
    end

    S -->|"Inbox messages"| X
    S -->|"Briefing, master data and events"| P
    S -->|"Scores"| F
    D -->|"Submit approved plan only"| S

    classDef ai fill:#e9e3fa,stroke:#8b72ba,color:#241b35
    classDef python fill:#dceeea,stroke:#568c80,color:#153831
    class M ai
    class F,X,R,C,P,D python
```

## Production and purchasing

- The simulator runs today's plan. Tomorrow's preview starts from today's simulated good units and material movements, with known future capacity and receipts. It is recalculated as new information arrives.
- Python schedules in station order and uses each product's routing. Within a station, an order's due-date distance and daily penalty guide priority. Continuing the same product receives a small preference. Runs respect setup minutes, stock, previous-station output, expected yield, and daily capacity. The scheduler works backward from finished demand to estimate upstream units required after scrap.
- The planner compares a normal schedule with an overtime schedule. It proposes overtime if the penalty for orders completed today is expected to exceed the overtime charge.
- Open-order material demand is calculated per station, so parts used later in the route are still needed when upstream work is complete. The forecast adds 25% of historical average daily product demand beyond the first three days as a simple buffer for incoming orders. Expected receipts reflect announced supplier delays. Supplier lead history provides a cushion for new purchases. The six-station schedule and material forecasts are heuristics.
- Purchases respect minimum quantities and multiples. Expediting is reserved for rush orders where the other parts and stations appear ready and estimated savings exceed the premium. The material projection shows the balance before proposed purchases so the reason for the recommendation is visible.

## AI harness and approvals

### LangGraph workflow for inbox messages

Each batch of new messages runs through one LangGraph graph (`backend/planner_graph.py`):

```mermaid
flowchart LR
    A["WhatsApp, email and alerts"] -->|"Via the simulator inbox"| S["Screen messages"]
    S -->|"Screened inbox batch"| R["Rules and validation"]
    R -->|"Safe messages, model available"| M["AI · LangChain / gpt-6-luna"]
    R -->|"Skip model, use rule results"| C["Cross-check and flag for review"]
    M -->|"Proposed facts and evidence"| C
    C -->|"Confirmed facts"| E["Python · draft plan"]
    C -->|"Flagged decisions"| H["Planner/Admin review"]
    E --> G["Approval gate · flags require confirmation"]
    H -->|"Review completed"| G
    G -->|"Planner approves"| D["Python · revalidate and dry-run"]
    D -->|"Approved plan only"| F["Factory simulator"]

    classDef ai fill:#e9e3fa,stroke:#8b72ba,color:#241b35
    classDef python fill:#dceeea,stroke:#568c80,color:#153831
    class M ai
    class S,R,C,E,D python
```

- **screen** keeps hostile or oversized messages away from the model; they go straight to review.
- **rules** always runs, so the planner works offline and every model reading has something to be checked against.
- **model** is a conditional node: LangGraph skips it when the model is switched off, has just failed (30-second cool-down) or there is nothing safe to read.
- **cross_check** uses a fact automatically only when the model and the rules agree. A model-only reading becomes a proposal for the planner.

The model call is a LangChain chain: a `ChatPromptTemplate` (system prompt + message data) piped into a chat model. Hosted providers use `ChatOpenAI`; local Ollama and the tests use a small `BaseChatModel` that sends the same payload through a plain function. Token counts come from LangChain's `usage_metadata`.

LangGraph is used only for reading messages. Scheduling, purchasing, validation and submitting stay in plain Python because they must be exact, fast (milliseconds) and repeatable.

The model reads inbox wording and returns typed facts with a quote. It receives the relevant master IDs and BOM context. The application checks types, IDs, ranges and evidence. Facts supported by the deterministic parser feed the draft automatically. Model-only proposals or disagreements require a planner to apply them. Explicit repair estimates can influence the draft and receive a review flag. The structured order book governs order quantities and due dates.

The model is deliberately given **no tool calls**: it only returns structured JSON facts. All tools that change the factory (`/plan`, `/inject`, `/reset`) are called by Python code after validation and human approval, so a hostile message cannot make the model act.

`backend/planner_prompt.txt` contains the versioned prompt (`factory-inbox-v1`); the version is logged with every call. The LangChain chat model calls the Ollama or OpenAI-compatible model endpoint and records model, prompt version, message IDs, status, latency, attempts and tokens. It retries once on selected temporary HTTP errors and pauses briefly after failure. Missing or rejected model output falls back to readable rules or an inbox review flag. The simulator provides the final execution check. A fresh briefing and another dry run are required just before approval is submitted.

## Security and load

- The launcher binds both services to loopback. The `user` account is view-only. The `planner` account can review messages, submit plans and use enabled practice controls. Flask checks the account role before processing writes. A signed session cookie and per-session token protect write requests. Repeated failed sign-ins pause for one minute. Set `USER_PASSWORD` and `PLANNER_PASSWORD` in `.env` or use the generated startup passwords. Disable practice endpoints before an unseen run.
- Optional access tokens (`PLANNER_ACCESS_TOKEN`, `USER_ACCESS_TOKEN` in `.env`, at least 32 characters) sign in without a password. On the sign-in page the token starts a normal session. Scripts send `Authorization: Bearer <token>` on `/api/` addresses; these calls carry no cookie, so another website cannot replay them and no form token is needed. The token decides the account, so the `user` token stays read-only. Tokens are compared in constant time, share the one-minute lockout with passwords, are never shown back on screen, and are removed from the simulator's environment by the launcher.
- Inbox text is untrusted. Common injection phrases are held for review, the model prompt treats messages as data, and model output cannot invoke simulator tools or submit plans. Dashboard text is escaped before rendering. A validated draft, current revision and explicit approval are required to commit.
- All dashboard users share one cached draft. One server-side event listener and one refresh worker coalesce events, with a three-second polling fallback. One background model worker processes up to three queued or active batches. Rules supply the first draft while the model is working. The browser polls for a new draft every two seconds. The target is eight seconds from event receipt to a visible rules-based draft under normal local load.
- Inbox facts and the trace live in memory for the session. Keep the planner running through a scenario. The local Flask server, single approval queue and shared planner account are sized for the capstone. A multi-user rollout would need persistent event storage and individual sign-in and access roles behind HTTPS.
