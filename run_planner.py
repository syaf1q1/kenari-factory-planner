"""Start the simulator and dashboard together on this computer."""

import argparse
import json
import os
import subprocess
import sys
import time
import webbrowser
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend"))
from planner_inbox import ROOT, load_env  # noqa: E402


def reachable(url, allow_sign_in=False):
    try:
        with urlopen(url, timeout=1) as response:
            return response.status == 200
    except HTTPError as error:
        return allow_sign_in and error.code == 401
    except OSError:
        return False


def detect_local_model():
    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=1) as response:
            models = {row["name"] for row in json.load(response).get("models", [])}
    except OSError:
        return None
    return next((name for name in ("granite4.2:3b", "qwen3.5:4b", "nemotron-3-nano:4b") if name in models), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="practice1.json", help="File name under simulator/scenarios/ or an absolute scenario path.")
    parser.add_argument("--local-ai", metavar="MODEL", help="Use this model from the running local Ollama server.")
    parser.add_argument("--rules-only", action="store_true", help="Run without a model for offline tests.")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    load_env()
    environment = dict(os.environ)
    if args.rules_only:
        environment.pop("LLM_API_KEY", None)
        environment.pop("OPENAI_API_KEY", None)
        environment["PLANNER_RULES_ONLY"] = "1"
    elif args.local_ai or not (environment.get("LLM_API_KEY") or environment.get("OPENAI_API_KEY") or environment.get("LLM_BASE_URL")):
        model = args.local_ai or detect_local_model()
        if model:
            environment["LLM_BASE_URL"] = "http://127.0.0.1:11434/v1"
            environment["LLM_MODEL"] = model
            environment.setdefault("LLM_TIMEOUT_SECONDS", "45")
            environment.pop("LLM_API_KEY", None)
            environment.pop("OPENAI_API_KEY", None)
            print(f"Local AI model: {model}", flush=True)

    factory = environment.get("FACTORY_URL", "http://127.0.0.1:8090").rstrip("/")
    dashboard = "http://127.0.0.1:" + environment.get("PLANNER_PORT", "8091")
    children = []
    try:
        if not reachable(factory + "/briefing"):
            if factory != "http://127.0.0.1:8090":
                raise RuntimeError(f"Could not reach the configured simulator at {factory}.")
            scenario = ROOT / "simulator" / "scenarios" / args.scenario
            if not scenario.is_file():
                raise RuntimeError(f"Scenario file not found: {scenario}")
            simulator_env = dict(environment, SCENARIO=str(scenario), MODE="manual",
                                 ALLOW_RESET=environment.get("PLANNER_PRACTICE", "1"))
            for secret in ("LLM_API_KEY", "OPENAI_API_KEY", "PLANNER_PASSWORD", "USER_PASSWORD",
                           "PLANNER_ACCESS_TOKEN", "USER_ACCESS_TOKEN"):
                simulator_env.pop(secret, None)
            # Bind this development simulator to the same local-only interface as the dashboard.
            children.append(subprocess.Popen([sys.executable, "-B", "-m", "flask", "--app", "simulator/app/server.py",
                                              "run", "--host", "127.0.0.1", "--port", "8090"],
                                             cwd=ROOT, env=simulator_env))
        if reachable(dashboard, allow_sign_in=True):
            raise RuntimeError(f"Port {environment.get('PLANNER_PORT', '8091')} already has a web server.")
        app = subprocess.Popen([sys.executable, "-B", "backend/planner_app.py"], cwd=ROOT, env=environment)
        children.append(app)
        for _ in range(25):
            if reachable(dashboard, allow_sign_in=True):
                break
            if app.poll() is not None:
                raise RuntimeError("Dashboard failed to start. Check the server output.")
            time.sleep(0.2)
        else:
            raise RuntimeError("Dashboard startup timed out.")
        print(f"Planner dashboard: {dashboard}  (Ctrl+C to stop)", flush=True)
        if not args.no_browser:
            webbrowser.open(dashboard)
        app.wait()
    except KeyboardInterrupt:
        pass
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
