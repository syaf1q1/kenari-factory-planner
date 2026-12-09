# Kenari Factory Planner

## Start on Windows

The project uses its own Python environment, a `.venv` folder inside the project (Python 3.12). It keeps this project's packages (Flask, LangGraph, LangChain) apart from other projects. `.venv` is not committed to GitHub, so create it once on each computer.

Run these commands in PowerShell from the project folder.

**First time only:** create the environment and install the packages.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Every time:** start the planner.

```powershell
.\.venv\Scripts\python.exe -B run_planner.py
```

You can also activate the environment once per PowerShell window with `.\.venv\Scripts\Activate.ps1`. The prompt then starts with `(.venv)`, and plain `python` uses the project environment, so every `python ...` command in this guide works as written. If Windows blocks the activation script, keep using `.\.venv\Scripts\python.exe` instead of `python`.

After the first setup, you can double-click **Start Planner.cmd** for future runs. It uses `.venv` automatically. The launcher starts the simulator on port 8090 and opens the planner at **http://127.0.0.1:8091**. Keep its window open. Press **Ctrl+C** to stop both servers started by the launcher. If your instructor already has a simulator running on port 8090, the launcher uses it.

## Sign in

Choose an account on the sign-in screen. The planner window shows a generated password for each account that has no password configured. For reusable passwords, set the two entries below in `.env` and restart the planner.

| Account | Username | Password setting | What it can do |
| --- | --- | --- | --- |
| User | `user` | `USER_PASSWORD` | View stations, orders, materials, changes, and results |
| Planner/Admin | `planner` | `PLANNER_PASSWORD` | Review inbox messages, approve and submit plans, and use practice controls when enabled |

Use **Sign out** in the sidebar to switch accounts.

### Sign in with an access token (optional)

An access token is a long secret code that signs in an account without its password. The token itself tells the planner which account it belongs to. It is switched off until you set it.

1. Make a token for each account you want (run it twice for two different tokens):

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. Put the values in `.env` as `PLANNER_ACCESS_TOKEN=` and `USER_ACCESS_TOKEN=`, then restart the planner. Tokens shorter than 32 characters stay off.
3. On the sign-in screen, open **Sign in with an access token instead** and paste the token.

Scripts can use the same token on `/api/` addresses without a cookie. For example, this reads the current plan:

```powershell
$token = (Get-Content .env | Where-Object { $_ -like 'PLANNER_ACCESS_TOKEN=*' }) -replace '^PLANNER_ACCESS_TOKEN=', ''
Invoke-RestMethod http://127.0.0.1:8091/api/snapshot -Headers @{ Authorization = "Bearer $token" } | Select-Object draft_id
```

The `user` token can only read. Treat both tokens like passwords: keep them in `.env`, never in code or screenshots, and replace one if it leaks.

## Open the Nuxt workspace

After signing in, the Nuxt workspace opens at **http://127.0.0.1:8091/workspace/**. Select a station to view its shift, a material to expand its forecast, or an inbox message to see the original text and extracted facts.

The workspace is built in this local folder. To build it after a fresh checkout or after editing the Vue files, use Node 22.13 or newer and run these commands from the project folder.

```powershell
cd frontend
npm.cmd ci
npm.cmd run build
cd ..
python -B run_planner.py
```

Flask serves the generated frontend, so you only launch the Python app for the demo. Read `frontend/app/app.vue` for the screen layout and API calls. The files under `frontend/app/components/` each handle one planner view.

## Test the replan

1. Open **Production**. Inspect a station's runs for today, expected capacity, and tomorrow's preliminary runs. Check an at-risk order in the queue.
2. Open **Practice controls**, select **Practice 1**, and reset the scenario if needed. Click **Inject S2 breakdown** while Day 1 is still a draft.
3. Open **Changes & inbox**. Check which S2 runs changed and which orders lost output. Confirm the day has not advanced.
4. Try **Inject supplier delay**. In **Materials**, look for a revised receipt date and a projected shortage. The **Custom demo** scenario starts with a delayed microcontroller order and is useful for examining the time-phased material table. In that scenario, the open IC-MCU1 purchase was promised for Day 2 and is now expected on Day 5.
5. Acknowledge any review items and click **Approve and submit**. The simulator runs the current day's plan and advances to the next day. In auto mode, a submission is held for the end of the day.

## Turn on AI

The launcher automatically uses a supported installed model if Ollama is already running and no provider configuration is set. On this computer you can explicitly select the installed Granite model.

```powershell
ollama list
python -B run_planner.py --local-ai granite4.2:3b
```

Start the Ollama app first if `ollama list` cannot connect. If you use a hosted provider, copy `.env.example` to `.env` and fill in `LLM_API_KEY`, `LLM_MODEL`, and `LLM_BASE_URL` as needed. The provider must support the OpenAI-compatible chat completions endpoint and JSON responses. Keep `.env` private.

Look at **Results → Model trace** for the prompt version, response status, token counts and duration. Refreshing the screen does not call the model again for messages already processed. A new briefing appears first with rule-based facts while the model reads the inbox in the background. Model proposals that differ from the rules wait for a planner to review them in **Changes & inbox**.

Use this command to test offline.

```powershell
python -B run_planner.py --rules-only
```

## Run the evaluation

```powershell
python -B tests/test_planner.py -v
python -B evaluation/evaluate.py
```

These commands measure your local model on the six-day custom scenario.

```powershell
$env:LLM_BASE_URL = 'http://127.0.0.1:11434/v1'
$env:LLM_MODEL = 'granite4.2:3b'
$env:LLM_TIMEOUT_SECONDS = '45'
python -B evaluation/evaluate.py --model --scenario custom_demo.json
```

The evaluator runs separate simulator copies through the original HTTP route handlers in-process. It does not reset or advance the simulator you are using in your browser. `--model` makes real inference requests and could incur charges with a hosted provider.

## Run an unseen scenario

If the instructor gives you a JSON file, stop the practice launcher and start a fresh run with the path to that file.

```powershell
$env:PLANNER_PRACTICE = '0'
python -B run_planner.py --scenario 'C:\path\to\instructor-scenario.json'
```

If the instructor runs the simulator, set `FACTORY_URL` to its address and start the planner. The dashboard reads the public API. The solver does not open scenario JSON or use future events from it. Scenario JSON is read by the simulator and the test evaluator.

### Run the whole unseen scenario automatically

To run every day of the scenario without clicking **Approve and submit**, give the same file to the evaluator. It plans and submits each day by itself on a separate simulator copy, runs the baseline client on the same scenario, and ends with a short summary: days run, baseline and planner cost, on-time share, message facts and replan time.

```powershell
python -B evaluation/evaluate.py --model --scenario 'C:\path\to\instructor-scenario.json' > $null
```

`> $null` hides the full JSON so only the summary shows. Leave it out to see every detail. `--model` uses the language model (less than one sen per scenario); leave it out to run on rules only. Automatic runs approve every flagged decision, so use them to show the score, and use the dashboard to show a human reviewing and approving.

## Read the code in this order

| File | What to look for |
| --- | --- |
| `backend/planner_rules.py` | `production()` walks each order through its route. `replenishment()` compares demand with stock and expected receipts. |
| `backend/planner_graph.py` | The LangGraph workflow for messages: `screen` → `rules` → `model` → `cross_check`. |
| `backend/planner_inbox.py` | `rule_fact()` is the offline parser. `Inbox.ask()` calls the model through a LangChain prompt and chat model and checks its answer. |
| `backend/planner_service.py` | `refresh()` builds a draft. `verify()` checks it. `commit()` submits it after the planner approves. |
| `backend/planner_app.py`, `backend/templates/`, `backend/static/` | Flask routes, sign-in and access checks. |
| `frontend/app/` | Nuxt planner screens. |
| `simulator/` | Instructor's simulator (`app/`), scenarios, history data, baseline client and Docker files. |
| `docs/assignment_brief.md` | The original assignment brief. |

Read [docs/DESIGN.md](docs/DESIGN.md) for the design and [docs/EVALUATION.md](docs/EVALUATION.md) for measured results and model costs. [README.md](README.md) has the folder map.
