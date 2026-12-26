import json
import networkx as nx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from engine import ITEMS, generate, routes, allocate, metrics

st.set_page_config(page_title="AEGIS | Waterloo Region", layout="wide")
with st.sidebar:
    st.title("AEGIS")
    st.caption("WATERLOO REGION  /  ONTARIO")
    live = st.toggle("Live fleet",key="live_mode")
    planning = not live and st.toggle("Stochastic planning",key="planning")
    study_mode = not live and not planning and st.toggle("Experiments", key="lab_mode")
    dynamic = not live and not planning and not study_mode and st.toggle("Fleet simulation", key="fleet_mode")
    st.subheader("Scenario settings")
    seed = st.number_input("Random seed", 0, 999999, 42)
    regional = st.toggle("Waterloo Region",value=True,key="regional")
    if regional:
        hubs = st.slider("Simulated depots",1,3,3)
        affected = st.slider("Affected residents per 1,000",1,100,15)
        towns = 7
        peak = st.checkbox("Peak traffic scenario",key="peak",help="Modeled delays of 12–32% by road type. No live traffic feed.")
        st.checkbox("Online street basemap",value=True,key="tiles",
                    help="Loads CARTO tiles over the internet. Routes and simulation work offline.")
        st.caption("Three cities and four townships · 2021 census baseline")
    else:
        affected = None
        hubs = st.slider("Warehouses", 1, 8, 3)
        towns = st.slider("Communities", 2, 40, 10)
    supply = st.slider("Stock as % of demand", 0, 150, 80, 5)
    closures = st.slider("Road closure probability (%)", 0, 100, 15, 5)
    capacity = st.slider("Capacity per road (kg)", 0, 5000, 1200, 100)
    st.caption("Seed changes demand, priority, stock mix and closures. Depots and travel estimates are illustrative." if regional else "Change the seed for a new region.")
settings = (seed,hubs,towns,supply,closures,capacity,affected,'peak' if regional and peak else 'normal')

if not live and st.session_state.get("playing"):
    st.session_state.playing = False
if study_mode:
    from lab import lab
    lab(settings)
    st.stop()

g = generate(*settings)
if live:
    from live_ui import dashboard
    dashboard(g,settings)
    st.stop()
if planning:
    from planning_ui import planner
    planner(g,settings)
    st.stop()
if dynamic:
    from fleet_ui import dashboard
    dashboard(g,settings)
    st.stop()
paths = routes(g)
plans = {m: allocate(g, paths, m) for m in ("LP", "Greedy", "Fair LP")}
stats = {m: metrics(g, p) for m, p in plans.items()}
st.title("Waterloo Region supply allocation" if regional else "Emergency supply allocation")
st.caption("Ontario · Simulated incident · OpenStreetMap routes · Research and education only" if regional else "Synthetic region · Research and education only")
method = st.radio("Displayed plan", plans.keys(), horizontal=True,
                  format_func=lambda m: "Linear programming" if m == "LP" else m)
plan = plans[method]
s = stats[method]
for col, label, value in zip(st.columns(4),
        ["Planned coverage", "Unmet units", "Transport cost", "Cost + shortage penalty"],
        [f"{s['coverage']:.1%}", f"{s['unmet']:,.1f}", f"${s['cost']:,.2f}", f"{s['objective']:,.1f}"]):
    col.metric(label, value, border=True)

isolated = [t for t,d in g.nodes(data=True) if "demand" in d and not any(b == t for a,b in paths)]
if isolated:
    st.warning("No open route from a warehouse to " + ", ".join(isolated))
left, right = st.columns([1.8, 1])
with left:
    st.subheader("Regional corridors" if regional else "Transport network")
    fig = go.Figure()
    loads = {}
    for p in plan:
        for a,b in nx.utils.pairwise(p["route"]):
            edge = tuple(sorted((a,b)))
            loads[edge] = loads.get(edge, 0) + p["units"] * ITEMS[p["resource"]][0]
    if regional:
        from street_map import street_map, inspect_routes
        st.plotly_chart(street_map(g,loads,focus=st.session_state.get("inspect_corridor")),config={"scrollZoom":True,"displaylogo":False},key="regional_map")
        inspect_routes(g)
    else:
        seen = set()
        for a,b,d in g.edges(data=True):
            load = loads.get(tuple(sorted((a,b))), 0)
            label, color = ("Closed", "#e86350") if d["closed"] else (
                ("In use", "#099687") if load else ("Open", "#a7b5c5"))
            x,y = zip(g.nodes[a]["pos"], g.nodes[b]["pos"])
            fig.add_scatter(x=x,y=y,mode="lines",name=label,legendgroup=label,
                showlegend=label not in seen, line=dict(color=color,width=3 if load else 1.6,
                dash="dot" if d["closed"] else "solid"),
                hovertemplate=f"{a} – {b} · {d['minutes']} min<br>{load:.1f} / {capacity} kg<extra></extra>")
            seen.add(label)
        for key, label, symbol, color in [("stock","Warehouse","square","#2856bc"),
                                          ("demand","Community","circle","#e69b21")]:
            nodes = [n for n in g if key in g.nodes[n]]
            x,y = zip(*(g.nodes[n]["pos"] for n in nodes))
            fig.add_scatter(x=x,y=y,text=nodes,mode="markers+text",textposition="top center",
                name=label,marker=dict(size=14,color=color,symbol=symbol),
                hovertext=[str(g.nodes[n][key]) for n in nodes],hoverinfo="text+name")
        fig.update_layout(height=490 if regional else 420,margin=dict(l=15,r=15,t=20,b=10),
            legend=dict(orientation="h"),xaxis=dict(visible=False),yaxis=dict(visible=False))
        st.plotly_chart(fig, config={"displaylogo":False})
with right:
    st.subheader("Resource coverage")
    for r in ITEMS:
        need = sum(d.get("demand",{}).get(r,0) for _,d in g.nodes(data=True))
        qty = sum(p["units"] for p in plan if p["resource"] == r)
        st.progress(min(1.,qty/need),text=f"{r} · {qty:,.1f} / {need:,} units")
    st.subheader("Plan comparison")
    st.table(pd.DataFrame([{"Plan":m,"Coverage":f"{v['coverage']:.1%}",
        "Cost":f"${v['cost']:,.0f}","Objective":f"{v['objective']:,.0f}"} for m,v in stats.items()]))
    st.caption("Lower objective is better. LP minimizes transport cost plus priority-weighted shortages. Fair LP first maximizes minimum reachable town coverage. Coverage counts units across all resources.")

if regional:
    st.subheader("Municipal coverage")
    records = []
    for n,d in g.nodes(data=True):
        if "demand" not in d:
            continue
        need = sum(d["demand"].values())
        served = sum(p["units"] for p in plan if p["destination"]==n)
        records.append({"Municipality":n,"Pickup area":d["centre"],"2021 residents":d["population"],
                        "Affected":d["affected"],"Requested":need,"Shortfall":round(need-served,1),
                        "Coverage":round(100*served/need,1)})
    st.dataframe(pd.DataFrame(records),hide_index=True,
                 column_config={"Coverage":st.column_config.ProgressColumn(min_value=0,max_value=100,format="%.1f%%")})
    st.caption("Population source · [2021 census figures in the BMA municipal study, p. 31](https://www.stratford.ca/media/5lcduc3v/2026-01-01_bma-study-2025.pdf#page=31). Each municipality has one representative pickup area. All requests and priorities are simulated.")

shipments, locations, model = st.tabs(["Shipments", "Inventory & demand", "Model assumptions"])
with shipments:
    frame = pd.DataFrame(plan, columns=["source","destination","resource","units","cost","minutes","route"])
    frame["route"] = frame["route"].map(" → ".join)
    if plan:
        st.dataframe(frame, hide_index=True)
    else:
        st.info("No feasible shipments with these settings.")
    st.download_button("Export plan CSV", frame.to_csv(index=False), f"{method}.csv")
with locations:
    rows = []
    for n,d in g.nodes(data=True):
        hub = "stock" in d
        for item,q in d.get("stock",d.get("demand")).items():
            used = sum(p["units"] for p in plan if p["resource"] == item and
                       p["source" if hub else "destination"] == n)
            rows.append(dict(location=n,resource=item,priority=d.get("priority"),
                             type="Stock" if hub else "Demand",initial=q,allocated=used,remaining=q-used))
    st.dataframe(pd.DataFrame(rows),hide_index=True)
    st.download_button("Export scenario JSON", json.dumps(nx.node_link_data(g),indent=2),
                       f"region-{seed}.json","application/json")
with model:
    st.write("All methods use one fastest open path per warehouse and community. Roads share a weight limit across both directions. Units are divisible. Plans do not simulate actual deliveries.")
    st.write("Food, water and medical units weigh 2, 5 and 1 kg. Transport costs $0.02 per kg-km. Each missing unit incurs 100, 150 or 300 penalty points respectively, multiplied by community priority (1 or 2).")
    st.write("Greedy ranks shipments once by net penalty savings per unit times initial demand divided by (1 + travel minutes), then fills each to its feasible limit.")




