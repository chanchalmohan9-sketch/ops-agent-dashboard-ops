"""
dashboard.py - Daily Operations Dashboard (opens in your web browser)

Run (in the ops-agent folder):
    python -m pip install streamlit
    python -m streamlit run dashboard.py

It reads the same CSV files in the data folder as ops_logic.py.
Change stock in the Inventory tab, click Save, and every chart updates.
"""
import pandas as pd
import pydeck as pdk
import streamlit as st

import ops_logic as ops

st.set_page_config(page_title="Daily Operations Dashboard", layout="wide")

RED, AMBER, GREEN = "#d9534f", "#f0ad4e", "#5cb85c"
STATUS_COLOUR = {"STOCKOUT RISK": RED, "REORDER": AMBER, "OK": GREEN}

# ---------------------------------------------------------------- load data
inv = pd.DataFrame(ops.check_inventory())
routes = {w: ops.plan_routes(w) for w in ("AM", "PM")}
staff = ops.staff_plan()
fleet = ops.vehicle_health()
layout = pd.DataFrame(ops.optimise_layout())

# ---------------------------------------------------------------- header + KPIs
st.title("Daily Operations Dashboard")
st.caption(f"Report date: {pd.Timestamp.today():%d %b %Y}  ·  Data folder: {ops.DATA}")

at_risk = int((inv.status == "STOCKOUT RISK").sum())
reorder = int((inv.status == "REORDER").sum())
total_km = sum(r["distance_km"] for w in routes.values() for r in w["routes"])
staff_gap = sum(s["gap"] for s in staff.values())
held_back = len(routes["AM"]["vehicles_held_back_for_safety"])

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("SKUs at stockout risk", at_risk)
k2.metric("SKUs to reorder", reorder)
k3.metric("Route km today", f"{total_km:.0f}")
k4.metric("Picker gap", staff_gap)
k5.metric("Vehicles held back", held_back)

# ---------------------------------------------------------------- today's actions
st.subheader("Today's actions")
st.caption("🔴 Red = do today  ·  🟡 Yellow = this week  ·  🟢 Green = all fine")


def show(level, text):
    {"red": st.error, "yellow": st.warning, "green": st.success}[level](text)


c1, c2, c3, c4 = st.columns(4)

with c1:
    with st.container(border=True):
        st.markdown("#### 📦 Purchase orders")
        for _, r in inv[inv.status == "STOCKOUT RISK"].iterrows():
            show("red", f"**Order {r.suggested_order_qty} × {r['name']}**  \n"
                        f"{r.days_of_cover} days of stock left · lead time {r.lead_time_days} days")
        for _, r in inv[inv.status == "REORDER"].iterrows():
            show("yellow", f"**Order {r.suggested_order_qty} × {r['name']}**  \n"
                           f"{r.days_of_cover} days of stock left · lead time {r.lead_time_days} days")
        ok = inv[inv.status == "OK"]["name"].tolist()
        if ok:
            show("green", f"**{len(ok)} items OK:** {', '.join(ok)}")

with c2:
    with st.container(border=True):
        st.markdown("#### 👷 Staff & drivers")
        for shift, s in staff.items():
            n_routes = len(routes["AM" if shift == "morning" else "PM"]["routes"])
            if s["gap"]:
                show("red", f"**{shift.title()}: short {s['gap']} picker(s)**  \n"
                            f"Cover from: {', '.join(s['possible_cover_from_other_shift'])}")
            else:
                show("green", f"**{shift.title()} pickers OK** ({len(s['pickers_available'])} for "
                              f"{s['pickers_needed']} needed)")
            if len(s["drivers_available"]) < n_routes:
                show("red", f"**{shift.title()}: short {n_routes - len(s['drivers_available'])} driver(s)**  \n"
                            f"{n_routes} routes, only {', '.join(s['drivers_available']) or 'nobody'} available")
            else:
                show("green", f"**{shift.title()} drivers OK**")
            if s["absent"]:
                show("yellow", f"{shift.title()} absent: {', '.join(s['absent'])}")

with c3:
    with st.container(border=True):
        st.markdown("#### 🔧 Fleet")
        for v in fleet["needs_attention"]:
            urgent = any(w in i for i in v["issues"]
                         for w in ("EXPIRED", "OVERDUE", "open issue", "status:"))
            soon = [i for i in v["issues"] if "expires in" in i and int(i.split("in ")[1].split()[0]) <= 7]
            show("red" if urgent or soon else "yellow",
                 f"**{v['vehicle']}** ({v['type']})  \n" + "  \n".join(v["issues"]))
        if fleet["all_clear"]:
            show("green", "**All clear:** " + ", ".join(fleet["all_clear"]))

with c4:
    with st.container(border=True):
        st.markdown("#### 🚚 Deliveries")
        for w, plan in routes.items():
            n_orders = sum(len(r["stops"]) for r in plan["routes"])
            km = sum(r["distance_km"] for r in plan["routes"])
            show("green", f"**{w}: {n_orders} orders planned**  \n"
                          f"{len(plan['routes'])} vehicles · {km:.0f} km")
            if plan["unassigned_orders"]:
                show("red", f"**{w}: not assigned** – {', '.join(plan['unassigned_orders'])}")
        if routes["AM"]["vehicles_held_back_for_safety"]:
            show("yellow", "**Held back for safety:** " +
                           ", ".join(routes["AM"]["vehicles_held_back_for_safety"]))

# ---------------------------------------------------------------- tabs
t_inv, t_route, t_staff, t_fleet, t_layout = st.tabs(
    ["📦 Inventory", "🚚 Routes", "👷 Staff", "🔧 Fleet", "🏬 Layout"])

with t_inv:
    st.markdown("**Days of stock left vs supplier lead time.** A blue bar shorter than its lead time "
                "means you will run out before new stock arrives.")
    chart = inv[["name", "days_of_cover", "lead_time_days"]].set_index("name")
    chart.columns = ["Days of stock left", "Lead time (days)"]
    st.bar_chart(chart, horizontal=True, stack=False, color=["#1f77b4", "#bdbdbd"], height=380,
                 x_label="Item", y_label="Days")
    st.dataframe(inv.style.map(lambda s: f"background-color:{STATUS_COLOUR.get(s, '')}55", subset=["status"]),
                 width="stretch", hide_index=True)

    st.markdown("---\n**Update today's stock** (edit the *on_hand* column, then click Save)")
    raw = pd.read_csv(ops.DATA / "inventory.csv")
    edited = st.data_editor(raw, hide_index=True, width="stretch",
                            disabled=[c for c in raw.columns if c != "on_hand"], key="inv_editor")
    if st.button("💾 Save stock and refresh"):
        edited.to_csv(ops.DATA / "inventory.csv", index=False)
        st.success("Saved. Refreshing…")
        st.rerun()

with t_route:
    window = st.radio("Delivery window", ["AM", "PM"], horizontal=True)
    plan = routes[window]
    if plan["vehicles_held_back_for_safety"]:
        st.warning("Held back for safety: " + ", ".join(plan["vehicles_held_back_for_safety"]))
    deliveries = pd.read_csv(ops.DATA / "deliveries.csv").set_index("order_id")
    palette = [[31, 119, 180], [214, 39, 40], [44, 160, 44], [148, 103, 189]]
    paths, points = [], []
    for i, r in enumerate(plan["routes"]):
        ids = [s.split(" ")[0] for s in r["stops"]]
        coords = [[ops.DEPOT[1], ops.DEPOT[0]]] + \
                 [[deliveries.loc[o, "lon"], deliveries.loc[o, "lat"]] for o in ids] + \
                 [[ops.DEPOT[1], ops.DEPOT[0]]]
        paths.append({"vehicle": r["vehicle"], "path": coords, "color": palette[i % 4]})
        for n, o in enumerate(ids, 1):
            points.append({"name": f"{n}. {deliveries.loc[o, 'customer']} ({r['vehicle']})",
                           "lon": deliveries.loc[o, "lon"], "lat": deliveries.loc[o, "lat"],
                           "color": palette[i % 4]})
    points.append({"name": "WAREHOUSE", "lon": ops.DEPOT[1], "lat": ops.DEPOT[0], "color": [0, 0, 0]})
    st.pydeck_chart(pdk.Deck(
        map_style=None,
        initial_view_state=pdk.ViewState(latitude=10.07, longitude=76.32, zoom=9.6),
        layers=[
            pdk.Layer("PathLayer", paths, get_path="path", get_color="color", width_min_pixels=4),
            pdk.Layer("ScatterplotLayer", points, get_position=["lon", "lat"], get_fill_color="color",
                      get_radius=350, pickable=True),
        ],
        tooltip={"text": "{name}"},
    ), height=480)
    st.dataframe(pd.DataFrame([{"Vehicle": r["vehicle"], "Load (kg)": r["load_kg"],
                                "Distance (km)": r["distance_km"], "Stops in order": " → ".join(r["stops"])}
                               for r in plan["routes"]]), width="stretch", hide_index=True)
    st.caption(f"Optimisation saved {plan['km_before_optimisation'] - plan['km_after_optimisation']:.1f} km "
               f"in this window. {plan['note']}")

with t_staff:
    df = pd.DataFrame([{"Shift": k.title(), "Pickers needed": v["pickers_needed"],
                        "Pickers available": len(v["pickers_available"])} for k, v in staff.items()]).set_index("Shift")
    st.bar_chart(df, stack=False, color=["#7f8c8d", "#1f77b4"], height=300,
                 x_label="Shift", y_label="Number of pickers")
    for k, v in staff.items():
        st.markdown(f"**{k.title()}** – available: {', '.join(v['pickers_available'])} · "
                    f"absent: {', '.join(v['absent']) or 'none'} · drivers: {', '.join(v['drivers_available'])} · "
                    f"forklift: {', '.join(v['forklift_certified'])}")

with t_fleet:
    rows = [{"Vehicle": v["vehicle"], "Type": v["type"], "Issues": " · ".join(v["issues"])}
            for v in fleet["needs_attention"]]
    rows += [{"Vehicle": v, "Type": "", "Issues": "All clear"} for v in fleet["all_clear"]]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

with t_layout:
    st.markdown("**Picks in the last 30 days** – A items go next to dispatch, C items to the back.")
    lc = layout.set_index("name")[["picks_30d"]].rename(columns={"picks_30d": "Picks (30 days)"})
    st.bar_chart(lc, horizontal=True, color="#1f77b4", height=380,
                 x_label="Item", y_label="Number of picks (last 30 days)")
    st.dataframe(layout, width="stretch", hide_index=True)
