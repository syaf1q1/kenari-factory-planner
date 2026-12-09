"""Run the shipped baseline and the planner against fresh, isolated simulator copies."""

import argparse
import io
import json
import runpy
import statistics
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SIMULATOR = ROOT / "simulator"
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(SIMULATOR / "app"))

from planner_inbox import Inbox, load_env  # noqa: E402
from planner_service import Planner  # noqa: E402
import server  # The simulator uses its original Flask routes in these tests.


class TestFactory:
    def __init__(self, scenario):
        with server.lock:
            data = json.loads((SIMULATOR / "scenarios" / scenario).read_text(encoding="utf-8"))
            server.state.update(sim=server.Sim(data), mode="manual",
                                day_started=time.time(), paused=False, submitted=False)
            server.state.pop("pending", None)
        self.client = server.app.test_client()

    def __call__(self, route, payload=None):
        response = self.client.get(route) if payload is None else self.client.post(route, json=payload)
        if response.status_code >= 400:
            raise ValueError(response.get_json())
        return response.get_json()


def baseline(scenario):
    factory = TestFactory(scenario)

    def local_request(request):
        route = request.selector
        payload = json.loads(request.data) if request.data else None
        return io.BytesIO(json.dumps(factory(route, payload)).encode())

    with patch("urllib.request.urlopen", local_request), patch.object(sys, "argv", ["baseline_client.py"]):
        with redirect_stdout(io.StringIO()):
            runpy.run_path(str(SIMULATOR / "baseline_client.py"))
    return factory("/report")


def expected_fact(event):
    kind = event["type"]
    if kind == "breakdown":
        expected = {"kind": kind, "station": event["station"]}
        if event["est_days"]:
            expected.update(start=event["announce_day"], end=event["announce_day"] + event["est_days"] - 1)
        return expected
    if kind == "bom_change":
        return dict(kind=kind, product=event["product"], effective=event["effective_day"],
                    old=event["remove"]["material"], **event["add"])
    if kind == "supplier_delay":
        return dict(kind=kind, supplier=event["supplier"], start=event["arr_from"],
                    end=event["arr_to"], delay=event["delay_days"])
    if kind == "quality_hold":
        return dict(kind=kind, material=event["material"], qty=event["qty"], start=event["day"])
    if kind == "yield_drop":
        return dict(kind=kind, station=event["station"], product=event.get("product"),
                    scrap=event["scrap"], start=min(event["days"]), end=max(event["days"]))
    if kind in {"new_order", "change_order"}:
        return dict(kind="order", order=event.get("order_id") or event["order"]["id"])
    return None


def planner_run(scenario, use_model=False):
    factory = TestFactory(scenario)
    planner = Planner(factory, Inbox(use_model=use_model))
    replan_times, blocked, shortages = [], 0, 0
    while True:
        snapshot = planner.refresh()
        if not snapshot["plan"]:
            break
        replan_times.append(snapshot["elapsed_ms"])
        blocked += sum(any(o["blockers"]) for o in snapshot["orders"])
        shortages += sum(m["shortage"] == snapshot["plan"]["day"] for m in snapshot["materials"])
        planner.commit(snapshot["draft_id"], True)
    known = {r["message"]["text"]: r["fact"] for r in planner.messages.values()}
    catalog = json.loads((SIMULATOR / "scenarios" / scenario).read_text(encoding="utf-8"))
    errors, correct, unsupported = [], 0, 0
    for event in catalog["events"]:
        if not event.get("message"):
            continue
        text = event["message"]["text"]
        expected = expected_fact(event)
        actual = known.get(text)
        if expected and actual and all(actual.get(k) == v for k, v in expected.items()):
            correct += 1
        else:
            unsupported += bool(actual and (not expected or any(actual.get(k) != v for k, v in expected.items())))
            errors.append({"text": text, "expected": expected, "actual": actual})
    return {
        "report": factory("/report"),
        "median_ms": round(statistics.median(replan_times), 1),
        "max_ms": max(replan_times),
        "blocked_order_days": blocked,
        "projected_same_day_shortages": shortages,
        "parse_correct": correct, "parse_total": correct + len(errors),
        "unsupported_or_incorrect_facts": unsupported, "parse_errors": errors,
        "model_calls": sum(row["attempts"] for row in planner.inbox.trace),
        "model_successes": sum(row["status"] == "ok" for row in planner.inbox.trace),
        "model_schema_valid_candidates": sum(row["accepted_schema"] for row in planner.inbox.trace),
        "model_agreed_facts": sum(row["source"] == "model + rules" for row in planner.messages.values()),
        "input_tokens": sum(row["input_tokens"] for row in planner.inbox.trace),
        "output_tokens": sum(row["output_tokens"] for row in planner.inbox.trace),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="store_true", help="Use the configured model and incur API cost if applicable.")
    parser.add_argument("--scenario", action="append",
                        help="File name under simulator/scenarios/ or a full path, such as an unseen scenario "
                             "from the instructor. Repeat for several. Default: the three built-in scenarios.")
    args = parser.parse_args()
    load_env()
    if args.model and not Inbox().enabled:
        parser.error("Configure a provider key or local LLM_BASE_URL in .env before using --model.")
    scenarios = args.scenario or ["practice1.json", "practice2.json", "custom_demo.json"]
    for name in scenarios:
        # A full path replaces the scenarios folder when joined, so both forms work below.
        if not (SIMULATOR / "scenarios" / name).is_file():
            parser.error(f"Scenario file not found: {name}")
    summary = {name: {"baseline": baseline(name), "planner": planner_run(name, args.model)} for name in scenarios}
    print(json.dumps(summary, indent=2))
    # A short summary on stderr, so it shows on screen even when the JSON above is saved to a file.
    for name, result in summary.items():
        base, plan = result["baseline"], result["planner"]
        saving = (1 - plan["report"]["total_cost"] / base["total_cost"]) * 100 if base["total_cost"] else 0.0
        print(f"\n{Path(name).name}: {plan['report']['day'] - 1} days run automatically\n"
              f"  Baseline cost:  RM {base['total_cost']:,.2f}\n"
              f"  Planner cost:   RM {plan['report']['total_cost']:,.2f}  ({saving:.1f}% lower)\n"
              f"  On time:        {base['kpi']['on_time_pct']}% -> {plan['report']['kpi']['on_time_pct']}%\n"
              f"  Message facts:  {plan['parse_correct']}/{plan['parse_total']} correct\n"
              f"  Replan time:    median {plan['median_ms']} ms, max {plan['max_ms']} ms", file=sys.stderr)
