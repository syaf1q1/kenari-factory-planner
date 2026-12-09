# Kenari Factory Planner

AI-assisted material supply and production planning for **Kenari Electronics** (fictional), built for Capstone 3. Every day, and whenever a new message or event arrives, the planner reads the factory briefing and the free-text inbox, re-plans production on the six stations and decides what materials to buy. It explains each change in plain words, and a human approves the plan before anything is sent to the factory.

- **AI reads the messages** (breakdowns, supplier delays, engineering changes, quality holds) and turns them into checked facts. Rules check every fact, and hostile messages are held for review and never reach the model.
- **Code makes the plan**: station-by-station scheduling, overtime only when it is cheaper than the late penalty, and purchasing from history-based forecasts and real supplier arrival dates.
- **The planner screens** show material needs, the job queue, station status and what changed, with before → after for every re-plan.
- **Results**: total cost is 17% lower than the baseline client on Practice 1, 7% lower on Practice 2 and 32% lower on our own scenario. Every applied message fact was correct. See [docs/EVALUATION.md](docs/EVALUATION.md).

## Quick start (Windows)

```powershell
python -m pip install -r requirements.txt
python -B run_planner.py
```

This starts the simulator on port 8090 and the planner at **http://127.0.0.1:8091**. Sign in with a password or an access token from `.env`. The full guide (AI setup, sign-in, building the Nuxt screens, the evaluation and the unseen-scenario run) is in [START_HERE.md](START_HERE.md).

## Folders

| Folder or file | What it holds |
| --- | --- |
| `run_planner.py`, `Start Planner.cmd` | One command that starts the simulator and the planner together |
| `backend/` | The planner itself (Python and Flask): web server, sign-in and access checks (`planner_app.py`), daily draft, validation and approval (`planner_service.py`), production and purchasing rules (`planner_rules.py`), AI message reading and guardrails (`planner_inbox.py`), the versioned AI prompt, the sign-in page and its styles |
| `frontend/` | Nuxt planner screens: Production, Materials, Changes and inbox, Results |
| `simulator/` | The instructor's simulator (`app/`), practice scenarios, 60-day history data, baseline client and Docker files |
| `evaluation/` | `evaluate.py`: compares the planner with the baseline client on each scenario (cost, on-time share, parsing accuracy, replan time, tokens) |
| `tests/` | Automated checks for sign-in, roles, tokens, prompt injection, stale drafts and replanning |
| `docs/` | [Design](docs/DESIGN.md), [evaluation and cost estimate](docs/EVALUATION.md), [video script](docs/video_script.md), [assignment brief](docs/assignment_brief.md), screenshots |
| `.env.example` | Settings to copy into `.env` (model, passwords, access tokens). `.env` itself is never committed. |

## Hand-in checklist

| Required | Where |
| --- | --- |
| Code and run instructions | `backend/`, `frontend/`, [START_HERE.md](START_HERE.md) |
| Design: users, flow, architecture, AI versus code, human approval | [docs/DESIGN.md](docs/DESIGN.md) |
| Planner visibility screens (section 4b) | `frontend/`, screenshots in [docs/DESIGN.md](docs/DESIGN.md) |
| Security, load and AI harness notes | [docs/DESIGN.md](docs/DESIGN.md) |
| Evaluation report and cost estimate | [docs/EVALUATION.md](docs/EVALUATION.md) |
| Live run on an unseen scenario | [START_HERE.md](START_HERE.md), "Run an unseen scenario" |
