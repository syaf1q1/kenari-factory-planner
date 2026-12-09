"""Production and purchasing rules. Inputs come from the published simulator API."""

import csv
import math
import statistics
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

HISTORY = Path(__file__).resolve().parent.parent / "simulator" / "history"


def read_history():
    orders, delays = defaultdict(float), defaultdict(list)
    with (HISTORY / "orders_history.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            orders[row["product"]] += int(row["qty"]) / 60
    with (HISTORY / "supplier_history.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            delay = max(0, int(row["actual_lead_days"]) - int(row["promised_lead_days"]))
            delays[row["supplier"]].append(delay)
    return dict(orders), {supplier: round(statistics.mean(values), 1) for supplier, values in delays.items()}


def active_bom(master, facts, product, day):
    lines = master["products"][product]["bom"][:]
    changes = sorted((f for f in facts if f["kind"] == "bom_change" and f["product"] == product),
                     key=lambda f: f["effective"])
    for change in changes:
        if change["effective"] <= day:
            lines = [line for line in lines if line["material"] != change["old"]]
            lines.append({key: change[key] for key in ("material", "qty", "station")})
    return lines


def normal_capacity(master, briefing, facts, station, day):
    capacity = master["stations"][station]["capacity_min_per_day"]
    fractions = [f["fraction"] for f in facts if f["kind"] == "breakdown" and f["station"] == station
                 and f["start"] <= day <= f["end"]]
    fraction = min(fractions or [1])
    if day == briefing["day"]:
        # The current status is authoritative. A repair estimate can be a day off.
        status = briefing["station_status"][station]
        fraction = {"DOWN": 0, "DEGRADED": 0.5, "UP": 1}[status]
        if status == "DEGRADED" and 0 < min(fractions or [1]) < 1:
            fraction = min(fractions)
    return capacity * fraction


def scrap_at(facts, product, station, day):
    estimates = [f["scrap"] for f in facts if f["kind"] == "yield_drop" and f["station"] == station
                 and f["product"] in (product, None) and f["start"] <= day <= f["end"]]
    return max(estimates + [0.01 if station == "S5" else 0.005])


def targets(master, facts, order, day):
    """Work backward from packed units so upstream stations cover downstream scrap."""
    route = sorted(master["products"][order["product"]]["routing_min_per_unit"])
    good_needed, result = order["qty"], {}
    for station in reversed(route):
        result[station] = good_needed
        keep = 1 - scrap_at(facts, order["product"], station, day)
        good_needed = max(0, math.ceil((good_needed - 0.49) / keep))
    return result


def arrivals(briefing, facts):
    results = []
    for po in briefing["purchase_orders"]:
        expected = po["promised_arrival"]
        sources = []
        for fact in facts:
            if (fact["kind"] == "supplier_delay" and po["supplier"] == fact["supplier"]
                    and po["ordered_day"] <= fact["announced"]
                    and fact["start"] <= expected <= fact["end"]):
                expected += fact["delay"]
                sources.append(fact["message_id"])
        results.append(dict(po, expected=expected, delay_messages=sources))
    return results


def stock_for_today(briefing, facts, pos):
    stock = defaultdict(float, briefing["stock"])
    for po in pos:
        if po["expected"] <= briefing["day"]:
            stock[po["material"]] += po["qty"]
    for fact in facts:
        if fact["kind"] == "quality_hold" and fact["start"] == briefing["day"]:
            material = fact["material"]
            stock[material] = max(0, stock[material] - fact["qty"])
    return stock


def production(master, briefing, facts, available_stock, extra=None):
    """Walk stations in order so this morning's upstream work can feed downstream."""
    extra = extra or {}
    day = briefing["day"]
    stock = defaultdict(float, available_stock)
    work = {o["id"]: dict(o["wip"]) for o in briefing["orders"]}
    goals = {o["id"]: targets(master, facts, o, day) for o in briefing["orders"]}
    bom = {product: active_bom(master, facts, product, day) for product in master["products"]}
    runs, blocked, used = [], defaultdict(set), {}
    for station in sorted(master["stations"]):
        normal = normal_capacity(master, briefing, facts, station, day)
        capacity = normal + extra.get(station, 0)
        minutes = capacity
        previous = briefing["last_product_on_station"][station]

        def priority(order):
            overdue = max(0, day - order["due"])
            due_soon = max(0, order["due"] - day)
            score = order["penalty_per_day"] / (1 + due_soon * 1.5) / (1 + overdue * 0.04)
            score *= 1.12 if previous == order["product"] else 1
            return -score, order["due"], order["id"]

        for order in sorted(briefing["orders"], key=priority):
            product, oid = order["product"], order["id"]
            route = master["products"][product]["routing_min_per_unit"]
            if station not in route:
                continue
            route_order = sorted(route)
            index = route_order.index(station)
            keep = 1 - scrap_at(facts, product, station, day)
            missing = goals[oid][station] - work[oid][station]
            requested = max(0, math.ceil((missing - 0.49) / keep))
            if not requested:
                continue
            upstream = work[oid][route_order[index - 1]] if index else math.ceil(order["qty"] * 1.15)
            feed = upstream - work[oid][station]
            setup = master["stations"][station]["setup_min"] if previous != product else 0
            by_time = max(0, math.floor((minutes - setup + 1e-9) / route[station]))
            needs = [line for line in bom[product] if line["station"] == station]
            by_stock = min([math.floor((stock[line["material"]] + 1e-9) / line["qty"]) for line in needs] or [10**9])
            qty = min(requested, feed, by_time, by_stock)
            if min(requested, feed, by_time) > by_stock:
                blocked[oid].update(line["material"] for line in needs
                                    if stock[line["material"]] < line["qty"] * min(requested, feed, by_time))
            if not by_time:
                blocked[oid].add(station + (" down" if not normal else " capacity"))
            if qty <= 0:
                continue
            runs.append({"order": oid, "station": station, "qty": qty})
            work[oid][station] += round(qty * keep)
            previous = product
            minutes -= setup + qty * route[station]
            for line in needs:
                stock[line["material"]] -= qty * line["qty"]
        used[station] = round(capacity - minutes, 2)
    return runs, work, blocked, used


def completion_value(master, briefing, work):
    value = 0
    for order in briefing["orders"]:
        final = max(master["products"][order["product"]]["routing_min_per_unit"])
        if order["due"] <= briefing["day"] and work[order["id"]][final] >= order["qty"]:
            value += order["penalty_per_day"]
    return value


def choose_production(master, briefing, facts, stock):
    normal = production(master, briefing, facts, stock)
    day = briefing["day"]
    max_extra = master["overtime"]["max_min_per_station_per_day"]
    extra = {s: max_extra for s in master["stations"] if normal_capacity(master, briefing, facts, s, day)}
    candidates = production(master, briefing, facts, stock, extra)
    overtime = {s: math.ceil(candidates[3][s] - normal_capacity(master, briefing, facts, s, day))
                for s in extra if candidates[3][s] > normal_capacity(master, briefing, facts, s, day)}
    added_value = completion_value(master, briefing, candidates[1]) - completion_value(master, briefing, normal[1])
    added_cost = sum(overtime.values()) * master["overtime"]["cost_per_min"]
    if overtime and added_value > added_cost:
        return *candidates[:3], overtime, f"Overtime costs RM {added_cost:g}. Estimated avoided penalty today is RM {added_value:g}."
    return *normal[:3], {}, ""


def demand_by_day(master, briefing, facts, history):
    day, last = briefing["day"], briefing["last_day"]
    demand = defaultdict(lambda: defaultdict(float))
    reasons = defaultdict(lambda: defaultdict(float))
    users = defaultdict(dict)
    for order in briefing["orders"]:
        product = order["product"]
        route = master["products"][product]["routing_min_per_unit"]
        for station in sorted(route):
            # Spread large jobs over the days needed by this station before the due date.
            daily_units = max(1, int(master["stations"][station]["capacity_min_per_day"] / route[station]))
            remaining = max(0, targets(master, facts, order, max(day, order["due"]))[station] - order["wip"][station])
            when = max(day, order["due"] - max(0, math.ceil(remaining / daily_units) - 1))
            while remaining > 0 and when <= last:
                work = min(remaining, daily_units)
                keep = 1 - scrap_at(facts, product, station, when)
                for line in active_bom(master, facts, product, when):
                    if line["station"] != station:
                        continue
                    material = line["material"]
                    qty = math.ceil((work - 0.49) / keep) * line["qty"]
                    demand[material][when] += qty
                    reasons[material][order["id"]] += qty
                    users[material][order["id"]] = order
                remaining -= work
                when += 1
    # Today's order book already contains known demand. Add a conservative buffer for
    # future, unbooked orders once their usual production lead time begins.
    for when in range(day + 4, min(last, day + 15) + 1):
        for product, average in history.items():
            for line in active_bom(master, facts, product, when):
                qty = average * 0.25 * line["qty"]
                demand[line["material"]][when] += qty
                reasons[line["material"]]["History forecast"] += qty
    return demand, reasons, users


def replenishment(master, briefing, facts, stock, pos, history):
    day, last = briefing["day"], briefing["last_day"]
    average_orders, supplier_delays = history
    demand, reasons, users = demand_by_day(master, briefing, facts, average_orders)
    buys, materials = [], []
    for mid, item in sorted(master["materials"].items()):
        incoming = [po for po in pos if po["material"] == mid]
        balance = stock[mid]
        timeline, shortage = [], None
        for when in range(day, last + 1):
            receipts = sum(po["qty"] for po in incoming if po["expected"] == when and when > day)
            balance += receipts - demand[mid][when]
            if balance < -0.01 and shortage is None:
                shortage = when
            timeline.append({"day": when, "required": round(demand[mid][when], 2), "incoming": receipts,
                             "balance": round(balance, 2)})

        buy = None
        if shortage is not None:
            options = []
            for option in item["supplier_options"]:
                padding = round(supplier_delays.get(option["supplier"], 0))
                for expedite in (False, True):
                    lead = master["expedite"]["lead_days"] if expedite else option["lead_days"] + padding
                    arrival = day + lead
                    if arrival > last or (not expedite and shortage > arrival + 2):
                        continue
                    end = min(last, max(arrival + 1, shortage + 2))
                    deficit = max((-row["balance"] for row in timeline if arrival <= row["day"] <= end), default=0)
                    if deficit <= 0:
                        continue
                    multiple = option["order_multiple"]
                    qty = math.ceil(max(deficit, option["moq"]) / multiple) * multiple
                    premium = qty * item["unit_cost"] * option["price_factor"] * (master["expedite"]["price_factor"] - 1) if expedite else 0
                    options.append(dict(material=mid, supplier=option["supplier"], qty=qty,
                                        expedite=expedite, arrival=arrival, premium=round(premium, 2)))
            standard = [option for option in options if not option["expedite"]]
            rush = [option for option in options if option["expedite"]]
            if standard:
                buy = min(standard, key=lambda o: (max(0, o["arrival"] - shortage), o["qty"], o["arrival"]))
            if rush:
                urgent = min(rush, key=lambda o: o["premium"])
                alternative = buy["arrival"] if buy else min(last + 1, day + min(o["lead_days"] for o in item["supplier_options"]))
                budget_units = urgent["qty"]
                savings = 0
                for order in sorted(users[mid].values(), key=lambda o: (o["due"], -o["penalty_per_day"])):
                    needed = reasons[mid][order["id"]]
                    if not order["rush"] or budget_units < needed or order["due"] > urgent["arrival"] + 1:
                        continue
                    # Avoid paying to ship a part early when the rush job is also
                    # waiting for another part or a down station.
                    ready = all(stock[other] + sum(po["qty"] for po in pos
                                                 if po["material"] == other and day < po["expected"] <= urgent["arrival"])
                                >= amount.get(order["id"], 0)
                                for other, amount in reasons.items() if other != mid)
                    route = master["products"][order["product"]]["routing_min_per_unit"]
                    machines_up = all(normal_capacity(master, briefing, facts, s, urgent["arrival"]) for s in route)
                    if ready and machines_up:
                        days_saved = min(3, max(0, alternative - max(urgent["arrival"], order["due"])))
                        savings += days_saved * order["penalty_per_day"]
                        budget_units -= needed
                if urgent["arrival"] < alternative and urgent["arrival"] <= shortage + 2 and savings * 0.5 > urgent["premium"]:
                    buy = urgent
            if buy:
                buys.append(buy)
        materials.append({"material": mid, "name": item["name"], "stock": round(stock[mid], 2),
                          "shortage": shortage, "timeline": timeline, "buy": buy, "on_order": incoming,
                          "needs": [{"order": name, "qty": round(qty, 2)}
                                    for name, qty in sorted(reasons[mid].items(), key=lambda row: -row[1])]})
    return buys, materials


def build_plan(master, briefing, facts, history):
    pos = arrivals(briefing, facts)
    stock = stock_for_today(briefing, facts, pos)
    runs, work, blocked, overtime, overtime_note = choose_production(master, briefing, facts, stock)
    buys, materials = replenishment(master, briefing, facts, stock, pos, history)
    plan = {"day": briefing["day"], "runs": runs, "overtime": overtime,
            "purchases": [{k: buy[k] for k in ("material", "supplier", "qty", "expedite")} for buy in buys]}
    return plan, {"materials": materials, "work": work,
                  "blocked": {key: sorted(value) for key, value in blocked.items()}, "overtime_note": overtime_note}


def tomorrow_runs(master, briefing, facts, dry):
    """Preview the next shift from the dry run, assuming no unannounced changes."""
    day = briefing["day"]
    if day >= briefing["last_day"]:
        return []
    next_day = day + 1
    projected = deepcopy(briefing)
    by_id = {order["id"]: order for order in projected["orders"]}
    stock = defaultdict(float, briefing["stock"])
    for arrival in dry.get("arrivals", []):
        stock[arrival["material"]] += arrival["qty"]
    for hold in dry.get("holds", []):
        stock[hold["material"]] -= hold["qty"]
    for run in dry["runs"]:
        order = by_id[run["order"]]
        station = run["station"]
        order["wip"][station] += run["done"]
        processed = run["done"] + run.get("scrapped", 0)
        if processed:
            projected["last_product_on_station"][station] = order["product"]
        for line in active_bom(master, facts, order["product"], day):
            if line["station"] == station:
                stock[line["material"]] -= line["qty"] * processed
    received = {row["po"] for row in dry.get("arrivals", [])}
    for po in arrivals(briefing, facts):
        if po["id"] not in received and po["expected"] <= next_day:
            stock[po["material"]] += po["qty"]
    for fact in facts:
        if fact["kind"] == "quality_hold" and fact["start"] == next_day:
            stock[fact["material"]] = max(0, stock[fact["material"]] - fact["qty"])
    projected["orders"] = [order for order in by_id.values() if order["wip"][max(order["wip"])] < order["qty"]]
    projected["day"] = next_day
    projected["station_status"] = {}
    for station in master["stations"]:
        minutes = normal_capacity(master, briefing, facts, station, next_day)
        regular = master["stations"][station]["capacity_min_per_day"]
        projected["station_status"][station] = "DOWN" if not minutes else "DEGRADED" if minutes < regular else "UP"
    return production(master, projected, facts, stock)[0]
