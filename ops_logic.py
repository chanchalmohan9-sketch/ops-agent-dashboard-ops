"""
ops_logic.py - the "hands" of the agent.

Plain Python functions that do the actual math. Claude (the "brain") decides
WHEN to call them and explains the results. Keep logic here, not in prompts:
numbers should come from code, never from the model's guesses.
"""
import csv
import math
from datetime import date, datetime
from pathlib import Path

DATA = Path(__file__).parent / "data"
DEPOT = (10.0300, 76.3200)  # warehouse location (lat, lon) - change to yours
Z_SERVICE = 1.65            # ~95% service level for safety stock


def _read(name):
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- 1. INVENTORY
def check_inventory():
    """Reorder point = demand during lead time + safety stock.
    Order quantity = EOQ (Economic Order Quantity)."""
    out = []
    for r in _read("inventory.csv"):
        d, sd = float(r["avg_daily_demand"]), float(r["demand_std"])
        lt, on_hand = float(r["lead_time_days"]), float(r["on_hand"])
        safety = Z_SERVICE * sd * math.sqrt(lt)
        rop = d * lt + safety
        annual = d * 365
        holding = 0.25 * float(r["unit_cost"])          # 25% of cost / year
        eoq = math.sqrt(2 * annual * float(r["order_cost"]) / holding)
        days_left = on_hand / d if d else float("inf")
        status = "STOCKOUT RISK" if days_left < lt else ("REORDER" if on_hand <= rop else "OK")
        out.append({
            "sku": r["sku"], "name": r["name"], "on_hand": int(on_hand),
            "reorder_point": round(rop), "safety_stock": round(safety),
            "days_of_cover": round(days_left, 1), "lead_time_days": int(lt),
            "suggested_order_qty": round(eoq) if status != "OK" else 0,
            "status": status,
        })
    order = {"STOCKOUT RISK": 0, "REORDER": 1, "OK": 2}
    return sorted(out, key=lambda x: (order[x["status"]], x["days_of_cover"]))


# ------------------------------------------------------------ 2. ROUTE OPTIMIZATION
def _km(a, b):
    """Haversine distance in km between two (lat, lon) points."""
    R = 6371
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def _route_len(pts):
    path = [DEPOT] + pts + [DEPOT]
    return sum(_km(path[i], path[i + 1]) for i in range(len(path) - 1))


def _nearest_neighbour(stops):
    left, route, cur = stops[:], [], DEPOT
    while left:
        nxt = min(left, key=lambda s: _km(cur, s["pt"]))
        route.append(nxt); left.remove(nxt); cur = nxt["pt"]
    return route


def _two_opt(route):
    """Repeatedly reverse segments while that shortens the route."""
    best, improved = route[:], True
    while improved:
        improved = False
        for i in range(len(best) - 1):
            for j in range(i + 2, len(best) + 1):
                cand = best[:i] + best[i:j][::-1] + best[j:]
                if _route_len([s["pt"] for s in cand]) < _route_len([s["pt"] for s in best]) - 1e-9:
                    best, improved = cand, True
    return best


def plan_routes(window="ALL"):
    """Assign orders to active vehicles by capacity, then optimise each route."""
    orders = [o for o in _read("deliveries.csv") if window == "ALL" or o["window"] == window]
    for o in orders:
        o["pt"] = (float(o["lat"]), float(o["lon"]))
        o["w"] = float(o["weight_kg"])
    # Only dispatch vehicles with no safety flags (open issue / expired docs)
    unsafe = {a["vehicle"] for a in vehicle_health()["needs_attention"]
              if any("open issue" in i or "EXPIRED" in i or "status" in i for i in a["issues"])}
    vans = [v for v in _read("vehicles.csv")
            if v["vehicle_id"] not in unsafe and v["type"] != "bike"]
    # Sweep: sort stops by angle around the depot, then cut the circle into
    # one slice per vehicle so work is shared (each slice capped by capacity)
    orders.sort(key=lambda o: math.atan2(o["pt"][0] - DEPOT[0], o["pt"][1] - DEPOT[1]))
    loads = {v["vehicle_id"]: [] for v in vans}
    unassigned = []
    target = sum(o["w"] for o in orders) / max(len(vans), 1)
    vi = 0
    for o in orders:
        placed = False
        while vi < len(vans):
            v = vans[vi]
            used = sum(x["w"] for x in loads[v["vehicle_id"]])
            last = vi == len(vans) - 1
            if used + o["w"] <= float(v["capacity_kg"]) and (last or used == 0 or used + o["w"] <= target * 1.2):
                loads[v["vehicle_id"]].append(o); placed = True; break
            vi += 1
        if not placed:
            unassigned.append(o["order_id"])
    plans, total_naive, total_opt = [], 0, 0
    for vid, stops in loads.items():
        if not stops:
            continue
        naive = _route_len([s["pt"] for s in stops])
        best = _two_opt(_nearest_neighbour(stops))
        opt = _route_len([s["pt"] for s in best])
        total_naive += naive; total_opt += opt
        plans.append({
            "vehicle": vid,
            "load_kg": sum(s["w"] for s in best),
            "stops": [f'{s["order_id"]} {s["customer"]} ({s["window"]})' for s in best],
            "distance_km": round(opt, 1),
        })
    return {
        "window": window,
        "vehicles_held_back_for_safety": sorted(unsafe),
        "routes": plans,
        "unassigned_orders": unassigned,
        "km_before_optimisation": round(total_naive, 1),
        "km_after_optimisation": round(total_opt, 1),
        "note": "Distances are straight-line (haversine). Use a road-distance API for production.",
    }


# ------------------------------------------------------------ 3. WAREHOUSE LAYOUT
def optimise_layout(slots_per_zone=3):
    """ABC slotting: fastest-moving SKUs go nearest the dispatch bay.
    A = top ~80% of picks, B = next 15%, C = rest."""
    items = sorted(_read("inventory.csv"), key=lambda r: -int(r["picks_last_30d"]))
    total = sum(int(r["picks_last_30d"]) for r in items)
    zones = ["Zone 1 (next to dispatch)", "Zone 2 (middle)", "Zone 3 (back)", "Zone 4 (top racks)"]
    cum, out = 0, []
    for i, r in enumerate(items):
        cum += int(r["picks_last_30d"])
        share = cum / total
        abc = "A" if share <= 0.80 else ("B" if share <= 0.95 else "C")
        out.append({"sku": r["sku"], "name": r["name"], "picks_30d": int(r["picks_last_30d"]),
                    "class": abc, "recommended_zone": zones[min(i // slots_per_zone, len(zones) - 1)]})
    return out


# ------------------------------------------------------------ 4. STAFF
def staff_plan(orders_expected_morning=None, orders_expected_evening=None, picks_per_person=25):
    """Compare available staff per shift with what order volume needs."""
    staff = _read("staff.csv")
    n_orders = len(_read("deliveries.csv"))
    exp = {"morning": orders_expected_morning or n_orders * 8,
           "evening": orders_expected_evening or n_orders * 4}
    out = {}
    for shift in ("morning", "evening"):
        avail = [s for s in staff if s["shift"] == shift and s["available"] == "yes"]
        absent = [s["name"] for s in staff if s["shift"] == shift and s["available"] == "no"]
        pickers = [s for s in avail if "picking" in s["skills"]]
        need = math.ceil(exp[shift] / picks_per_person)
        cover_from = [f'{s["name"]} ({s["shift"]})' for s in staff
                      if s["shift"] != shift and s["available"] == "yes" and "picking" in s["skills"]]
        out[shift] = {
            "expected_orders": exp[shift], "pickers_needed": need,
            "pickers_available": [s["name"] for s in pickers],
            "gap": max(0, need - len(pickers)), "absent": absent,
            "drivers_available": [s["name"] for s in avail if "driving" in s["skills"]],
            "forklift_certified": [s["name"] for s in avail if "forklift" in s["skills"]],
            "possible_cover_from_other_shift": cover_from if need > len(pickers) else [],
        }
    return out


# ------------------------------------------------------------ 5. VEHICLES
def vehicle_health(today=None):
    today = today or date.today()
    alerts, ok = [], []
    for v in _read("vehicles.csv"):
        issues = []
        since = int(v["odometer_km"]) - int(v["last_service_km"])
        interval = int(v["service_interval_km"])
        if since >= interval:
            issues.append(f"service OVERDUE by {since - interval} km")
        elif since >= 0.9 * interval:
            issues.append(f"service due in {interval - since} km")
        for doc in ("insurance_expiry", "fitness_expiry"):
            days = (datetime.strptime(v[doc], "%Y-%m-%d").date() - today).days
            if days < 0:
                issues.append(f"{doc.split('_')[0]} EXPIRED {-days} days ago - do not dispatch")
            elif days <= 30:
                issues.append(f"{doc.split('_')[0]} expires in {days} days")
        if v["open_issue"]:
            issues.append(f"open issue: {v['open_issue']}")
        if v["status"] != "active":
            issues.append(f"status: {v['status']}")
        (alerts if issues else ok).append({"vehicle": v["vehicle_id"], "type": v["type"], "issues": issues})
    return {"needs_attention": alerts, "all_clear": [o["vehicle"] for o in ok]}


if __name__ == "__main__":  # quick self-test: python ops_logic.py
    import json
    for fn in (check_inventory, plan_routes, optimise_layout, staff_plan, vehicle_health):
        print(f"\n===== {fn.__name__} =====")
        print(json.dumps(fn(), indent=2, default=str)[:1500])
