# Kenari Factory Planner

## Start on Windows

Run these commands in PowerShell from the project folder.

```powershell
python -m pip install -r requirements.txt
python -B run_planner.py
```

After installing Flask, you can double-click **Start Planner.cmd** for future runs. The launcher starts the simulator on port 8090 and opens the planner at **http://127.0.0.1:8091**. Keep its window open. Press **Ctrl+C** to stop both servers started by the launcher. If your instructor already has a simulator running on port 8090, the launcher uses it.

## Sign in

Sign in with username **planner**. Use the startup password shown in the planner window. If you want to reuse the same password each time, set `PLANNER_PASSWORD` in `.env` and restart the planner. Use **Sign out** in the dashboard header when you finish.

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
python -B -m unittest -v test_planner
python -B evaluate.py
```

These commands measure your local model on the six-day custom scenario.

```powershell
$env:LLM_BASE_URL = 'http://127.0.0.1:11434/v1'
$env:LLM_MODEL = 'granite4.2:3b'
$env:LLM_TIMEOUT_SECONDS = '45'
python -B evaluate.py --model --scenario custom_demo.json
```

The evaluator runs separate simulator copies through the original HTTP route handlers in-process. It does not reset or advance the simulator you are using in your browser. `--model` makes real inference requests and could incur charges with a hosted provider.

## Run an unseen scenario

If the instructor gives you a JSON file, stop the practice launcher and start a fresh run with the path to that file.

```powershell
$env:PLANNER_PRACTICE = '0'
python -B run_planner.py --scenario 'C:\path\to\instructor-scenario.json'
```

If the instructor runs the simulator, set `FACTORY_URL` to its address and start the planner. The dashboard reads the public API. The solver does not open scenario JSON or use future events from it. Scenario JSON is read by the simulator and the test evaluator.

## Read the code in this order

| File | What to look for |
| --- | --- |
| `planner_rules.py` | `production()` walks each order through its route. `replenishment()` compares demand with stock and expected receipts. |
| `planner_inbox.py` | `rule_fact()` is the offline parser. `Inbox.ask()` batches messages and checks model responses. |
| `planner_service.py` | `refresh()` builds a draft. `verify()` checks it. `commit()` submits it after the planner approves. |
| `planner_app.py`, `templates/`, `static/` | Flask routes and the dashboard. |
| `app/`, `baseline_client.py`, `README.md` | Original simulator, baseline, and assignment brief. |

Read [DESIGN.md](DESIGN.md) for the design and [EVALUATION.md](EVALUATION.md) for measured results and model costs.
