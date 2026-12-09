"""Connect the rules, inbox and simulator. Keep one draft for all planner views."""

import hashlib
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

from planner_inbox import Inbox
from planner_rules import build_plan, normal_capacity, read_history, tomorrow_runs

TARGET_MS = 8000


class Factory:
    def __init__(self, base=None):
        self.base = (base or os.getenv("FACTORY_URL", "http://127.0.0.1:8090")).rstrip("/")

    def __call__(self, route, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + route, body, {"Content-Type": "application/json"})
        with urlopen(request, timeout=2) as response:
            return json.load(response)


def revision(briefing):
    # The clock countdown changes even when there is nothing to re-plan.
    planning_state = {k: v for k, v in briefing.items() if k != "clock"}
    encoded = json.dumps(planning_state, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def validate_plan(plan, master, briefing):
    orders = {order["id"]: order for order in briefing["orders"]}
    if briefing["finished"] or plan["day"] != briefing["day"]:
        raise ValueError("This plan is for an old or finished day.")
    seen = set()
    for run in plan["runs"]:
        order = orders.get(run["order"])
        key = (run["order"], run["station"])
        if (not order or run["station"] not in order["wip"] or key in seen
                or type(run["qty"]) is not int or not 0 < run["qty"] <= order["qty"] * 1.15 + 1):
            raise ValueError("Invalid station run.")
        seen.add(key)
    for station, minutes in plan["overtime"].items():
        if (station not in master["stations"] or type(minutes) is not int
                or not 0 <= minutes <= master["overtime"]["max_min_per_station_per_day"]):
            raise ValueError("Invalid overtime.")
    seen.clear()
    for buy in plan["purchases"]:
        material = master["materials"].get(buy["material"], {})
        option = next((o for o in material.get("supplier_options", []) if o["supplier"] == buy["supplier"]), None)
        if (not option or buy["material"] in seen or type(buy["expedite"]) is not bool
                or type(buy["qty"]) is not int or buy["qty"] < option["moq"] or buy["qty"] % option["order_multiple"]):
            raise ValueError("Invalid purchase.")
        seen.add(buy["material"])


def verify(factory, plan, master, briefing):
    """Trim any runs the simulator would cut down, then check the revised plan."""
    checks = []
    for _ in range(3):
        validate_plan(plan, master, briefing)
        result = factory("/plan?dry_run=1", plan)
        if result.get("warnings") or result.get("error"):
            raise ValueError("Simulator dry run rejected this draft.")
        by_run = {(r["order"], r["station"]): r for r in result["runs"]}
        if (len(by_run) != len(plan["runs"]) or any(r["limited_by"] == "invalid" for r in by_run.values())
                or len(result["purchases"]) != len(plan["purchases"])):
            raise ValueError("Simulator dry run returned an unexpected result.")
        revised = []
        for run in plan["runs"]:
            row = by_run[(run["order"], run["station"])]
            processed = row["done"] + row.get("scrapped", 0)
            if processed < run["qty"]:
                reason = row["limited_by"] or "execution limit"
                checks.append(f'{run["order"]} at {run["station"]} reduced from {run["qty"]} to {processed} ({reason}).')
            if processed:
                revised.append(dict(run, qty=processed))
        overtime = {}
        for station, requested in plan["overtime"].items():
            summary = result["capacity_used"][station]
            regular = summary["capacity"] - requested
            used = max(0, math.ceil(summary["used"] - regular))
            if used:
                overtime[station] = min(requested, used)
        if revised == plan["runs"] and overtime == plan["overtime"]:
            return plan, result, checks
        plan = dict(plan, runs=revised, overtime=overtime)
    raise ValueError("The simulator could not verify a stable plan.")


def changes(previous, plan):
    if not previous or previous["day"] != plan["day"]:
        return []
    old_runs = {(r["station"], r["order"]): r["qty"] for r in previous["runs"]}
    new_runs = {(r["station"], r["order"]): r["qty"] for r in plan["runs"]}
    lines = [f"{station} {order}: {old_runs.get((station, order), 0)} → {new_runs.get((station, order), 0)} units."
             for station, order in sorted(old_runs.keys() | new_runs.keys())
             if old_runs.get((station, order)) != new_runs.get((station, order))]
    old_buys = {row["material"]: row for row in previous["purchases"]}
    new_buys = {row["material"]: row for row in plan["purchases"]}

    def describe(buy):
        if not buy:
            return "none"
        mode = "expedited" if buy["expedite"] else "standard"
        return f'{buy["qty"]} from {buy["supplier"]} ({mode})'

    for material in sorted(old_buys.keys() | new_buys.keys()):
        if old_buys.get(material) != new_buys.get(material):
            lines.append(f"Buy {material}: {describe(old_buys.get(material))} → {describe(new_buys.get(material))}.")
    if previous["overtime"] != plan["overtime"]:
        lines.append(f'Total overtime: {sum(previous["overtime"].values())} → {sum(plan["overtime"].values())} minutes.')
    return lines


def order_changes(previous, current):
    if not previous:
        return []
    old = {order["id"]: order for order in previous["orders"]}
    new = {order["id"]: order for order in current["orders"]}
    lines = []
    for oid in sorted(new.keys() - old.keys()):
        order = new[oid]
        priority = "Rush order" if order["rush"] else "New order"
        lines.append(f'{priority} {oid}: {order["qty"]} {order["product"]}, due Day {order["due"]}.')
    for oid in sorted(old.keys() & new.keys()):
        left, right = old[oid], new[oid]
        if (left["qty"], left["due"], left["rush"]) != (right["qty"], right["due"], right["rush"]):
            lines.append(f'{oid}: {left["qty"]} → {right["qty"]} units, due Day {left["due"]} → Day {right["due"]}.')
    if previous["day"] == current["day"]:
        lines.extend(f"{oid} removed from the open order queue." for oid in sorted(old.keys() - new.keys()))
    return lines


class Planner:
    def __init__(self, factory=None, inbox=None):
        self.factory = factory or Factory()
        self.inbox = inbox or Inbox(use_model=os.getenv("PLANNER_RULES_ONLY") != "1")
        self.history = read_history()
        self.lock = threading.RLock()
        self.model_worker = None
        self.model_jobs = 0
        self.generation = 0
        self.clear()

    def clear(self):
        self.generation += 1
        self.master = None
        self.messages = {}
        self.snapshot = None
        self.previous_day = 0

    def enable_background_ai(self):
        if self.inbox.enabled:
            self.model_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inbox-ai")

    def finish_model_batch(self, messages, master, last_day, generation):
        try:
            parsed = self.inbox.extract(messages, master, last_day)
            with self.lock:
                if generation != self.generation:
                    return
                for row in parsed:
                    mid = row["message"]["id"]
                    if not self.messages[mid].get("reviewed"):
                        self.messages[mid] = row
                self.refresh(force=True)
        finally:
            with self.lock:
                self.model_jobs -= 1

    def refresh(self, force=False):
        with self.lock:
            started = time.perf_counter()
            briefing = self.factory("/briefing")
            day = briefing["day"]
            if day < self.previous_day:
                self.clear()
            self.previous_day = day
            key = revision(briefing)
            if self.snapshot and self.snapshot["revision"] == key and not force:
                return self.snapshot
            if self.master is None:
                self.master = self.factory("/master")
            new_messages = [m for m in briefing["inbox"] if m["id"] not in self.messages]
            for row in self.inbox.extract(new_messages, self.master, briefing["last_day"],
                                          use_model=self.model_worker is None):
                self.messages[row["message"]["id"]] = row
            if self.model_worker and new_messages and self.model_jobs < 3:
                self.model_jobs += 1
                self.model_worker.submit(self.finish_model_batch, new_messages, self.master,
                                         briefing["last_day"], self.generation)
            report = self.factory("/report")
            snapshot = {"briefing": briefing, "report": report, "revision": key, "plan": None,
                        "messages": list(self.messages.values())[-100:], "ai_enabled": self.inbox.enabled,
                        "ai_trace": self.inbox.trace[-10:],
                        "target_ms": TARGET_MS, "last_day": briefing["last_day"]}
            if not briefing["finished"]:
                snapshot.update(self.make_draft(briefing))
            snapshot["order_changes"] = order_changes(self.snapshot["briefing"] if self.snapshot else None, briefing)
            if self.snapshot and self.snapshot["revision"] == key:
                snapshot["before"] = self.snapshot.get("before")
                snapshot["differences"] = snapshot.get("differences") or self.snapshot.get("differences")
                snapshot["order_changes"] = snapshot["order_changes"] or self.snapshot["order_changes"]
            draft = json.dumps([key, snapshot["plan"], snapshot["messages"]], sort_keys=True).encode()
            snapshot["draft_id"] = hashlib.sha256(draft).hexdigest()
            snapshot["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            self.snapshot = snapshot
            return snapshot

    def make_draft(self, briefing):
        day = briefing["day"]
        facts = [dict(row["fact"], announced=row["message"]["day"], message_id=mid)
                 for mid, row in self.messages.items() if row["fact"]]
        proposed, view = build_plan(self.master, briefing, facts, self.history)
        plan, dry, adjustments = verify(self.factory, proposed, self.master, briefing)
        preview = tomorrow_runs(self.master, briefing, facts, dry)
        previous = self.snapshot.get("plan") if self.snapshot else None
        differences = changes(previous, plan)
        if previous and previous["day"] == day:
            last_receipts = {po["id"]: po["expected"] for material in self.snapshot["materials"] for po in material["on_order"]}
            for material in view["materials"]:
                for po in material["on_order"]:
                    expected = last_receipts.get(po["id"])
                    if expected is not None and expected != po["expected"]:
                        differences.append(f'{po["id"]} {po["material"]}: arrival Day {expected} → Day {po["expected"]}.')
        stations = []
        for station, info in sorted(self.master["stations"].items()):
            tomorrow = [{"day": future, "capacity": normal_capacity(self.master, briefing, facts, station, future)}
                        for future in range(day + 1, min(day + 4, briefing["last_day"]) + 1)]
            repair = [f["end"] + 1 for f in facts if f["kind"] == "breakdown" and f["station"] == station
                      and f["start"] <= day <= f["end"]]
            limit = dry["capacity_used"][station]
            stations.append(dict(station=station, name=info["name"], status=briefing["station_status"][station],
                                 return_day=max(repair, default=None), future=tomorrow,
                                 used=limit["used"], capacity=limit["capacity"], overtime=plan["overtime"].get(station, 0),
                                 runs=[r for r in dry["runs"] if r["station"] == station],
                                 tomorrow_runs=[r for r in preview if r["station"] == station]))
        orders = []
        for order in sorted(briefing["orders"], key=lambda o: (o["due"], -o["penalty_per_day"])):
            final = max(order["wip"])
            projected = order["wip"][final] + sum(r["done"] for r in dry["runs"]
                                                  if r["station"] == final and r["order"] == order["id"])
            blockers = view["blocked"].get(order["id"], [])
            remaining = order["qty"] - projected
            risk = remaining > 0 and (order["due"] <= day + 2 or (blockers and order["due"] <= day + 4))
            orders.append(dict(order, projected=projected, risk=bool(risk), blockers=blockers))
        approvals = [f'{b["material"]}: approve {b["qty"]} expedited units from {b["supplier"]}.'
                     for b in plan["purchases"] if b["expedite"]]
        if plan["overtime"]:
            cost = sum(plan["overtime"].values()) * self.master["overtime"]["cost_per_min"]
            approvals.append(f"Approve {sum(plan['overtime'].values())} overtime minutes (RM {cost:g}).")
        if any(row["review"] and not row.get("reviewed") for row in self.messages.values()):
            approvals.append("Review flagged inbox messages and estimates.")
        return dict(plan=plan, before=previous, differences=differences,
                    materials=view["materials"], orders=orders, stations=stations, approvals=approvals,
                    adjustments=adjustments, overtime_note=view["overtime_note"] if plan["overtime"] else "",
                    arrivals_today=dry.get("arrivals", []), holds_today=dry.get("holds", []))

    def review(self, message_id, accept_model, draft_id):
        with self.lock:
            if self.refresh()["draft_id"] != draft_id:
                raise ValueError("A newer inbox is available. Review the latest message.")
            row = self.messages.get(message_id)
            if not row or not row["review"] or row.get("reviewed"):
                raise ValueError("This inbox message is no longer awaiting review.")
            reviewed = dict(row, reviewed=True)
            if accept_model:
                if not row["proposed"]:
                    raise ValueError("This message has no model proposal to apply.")
                reviewed.update(fact=row["proposed"], source="model + planner approval")
            self.messages[message_id] = reviewed
            self.refresh(force=True)

    def commit(self, key, consent):
        with self.lock:
            snapshot = self.refresh()
            if snapshot["draft_id"] != key or not snapshot["plan"]:
                raise ValueError("A newer briefing is available. Review the latest draft.")
            if snapshot["briefing"]["clock"]["plan_submitted_today"]:
                raise ValueError("The simulator already accepted a plan for today.")
            if snapshot["approvals"] and not consent:
                raise ValueError("Acknowledge the flagged decisions before submitting.")
            plan = snapshot["plan"]
            fresh = self.factory("/briefing")
            if revision(fresh) != snapshot["revision"]:
                raise ValueError("The simulator briefing changed. Refresh the draft.")
            verified, _, _ = verify(self.factory, plan, self.master, fresh)
            if verified != plan:
                raise ValueError("The dry run changed. Refresh and review the latest draft.")
            result = self.factory("/plan", plan)
            if result.get("error"):
                raise ValueError(result["error"])
            if result.get("accepted"):
                snapshot["briefing"]["clock"]["plan_submitted_today"] = True
            return result


def watch_factory(planner, wake):
    """One SSE consumer for the whole dashboard. The worker coalesces event bursts."""
    factory = planner.factory
    while True:
        try:
            with urlopen(factory.base + "/events/stream", timeout=20) as stream:
                for line in stream:
                    if line.startswith(b"event:"):
                        event = line.decode().split(":", 1)[1].strip()
                        if event == "reset":
                            with planner.lock:
                                planner.clear()
                        if event in {"hello", "reset", "day_started", "event_injected", "clock"}:
                            wake.set()
        except OSError:
            wake.set()
            time.sleep(3)
