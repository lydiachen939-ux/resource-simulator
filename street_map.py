"""Geographic view of street paths and current SimPy vehicle positions."""
from bisect import bisect_left
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from waterloo import network


def moving_point(points, fraction):
    elapsed=max(0,min(1,fraction))*points[-1][2]
    i=max(1,bisect_left(points,elapsed,key=lambda p:p[2]))
    a,b=points[i-1:i+1]
    ratio=(elapsed-a[2])/max(.00001,b[2]-a[2])
    return [a[j]+ratio*(b[j]-a[j]) for j in range(2)],i


def vehicle_location(run,v,roads):
    state=run.vehicles[v]
    a=state["node"]
    if state["status"] not in ("Driving","Returning","Relief","Rendezvous"):
        return roads["sites"][a],[]
    path=state["path"]
    points=roads["routes"][a][path[1]]["points"]
    current,i=moving_point(points,(run.now-state["start"])/(state["arrival"]-state["start"]))
    line=[current,*points[i:]]
    for u,w in zip(path[1:],path[2:]):
        line.extend(roads["routes"][u][w]["points"][1:])
    return current,line


def street_map(g,loads,run=None,focus=None):
    roads=network(g.graph["profile"])
    fig=go.Figure()
    seen=set()

    def line(points,label,color,width,tip):
        fig.add_scattermap(lon=[p[0] for p in points],lat=[p[1] for p in points],
            mode="lines",name=label,legendgroup=label,showlegend=label not in seen,
            line=dict(width=width,color=color),hovertemplate=tip+"<extra></extra>")
        seen.add(label)

    def dots(names,coords,label,color,size):
        if names:
            fig.add_scattermap(lon=[p[0] for p in coords],lat=[p[1] for p in coords],
                mode="markers",name=label,marker=dict(size=size,color=color),
                text=names,hovertemplate="%{text}<extra></extra>")

    for a,b,d in sorted(g.edges(data=True),key=lambda e:(e[2]["closed"],loads.get(tuple(sorted(e[:2])),0))):
        qty=loads.get(tuple(sorted((a,b))),0)
        label,color,width=("Closed","#d44836",4) if d["closed"] else (
            ("Allocated","#00796b",4) if qty else ("Open","#8397ab",2))
        tip=f"{a} ↔ {b}<br>{d['km']:.1f} km · {d['minutes']} min · {label}"
        if run is None:
            tip+=f"<br>{qty:,.0f} / {d['capacity']:,} kg"
        for u,v in ((a,b),(b,a)):
            line(roads["routes"][u][v]["points"],label,color,width,tip)
    if focus and g.has_edge(*focus):
        a,b=focus
        line(roads["routes"][a][b]["points"],"Selected","#7c3aed",5,f"{a} → {b}")
    for k,label,color in [("demand","Pickup","#c27b08"),("stock","Depot","#234dd1")]:
        names=[n for n in g if k in g.nodes[n]]
        dots(names,[roads["sites"][n] for n in names],label,color,14)
    if run:
        sites=sorted({p["meet"] for p in run.pending.values()})
        dots(sites,[roads["sites"][n] for n in sites],"Meeting","#c02682",19)
        names,coords=[],[]
        for v,state in run.vehicles.items():
            pos,path=vehicle_location(run,v,roads)
            if path:
                line(path,"Driving","#008573",4,v)
            names.append(f"{v} · {state['status']} · {state['kg']} kg")
            coords.append(pos)
        dots(names,coords,"Truck","#12243b",10)
    fig.update_layout(map=dict(style="carto-positron" if st.session_state.get("tiles",True) else "white-bg",
        center=dict(lon=-80.524,lat=43.447),zoom=8.9),height=540,
        margin=dict(l=0,r=0,b=0,t=0),legend=dict(orientation="h"),uirevision="waterloo")
    return fig


def attribution(g):
    info=g.graph["osm"]
    st.caption(f"[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · "
               f"[Geofabrik Ontario](https://download.geofabrik.de/north-america/canada/ontario/) · "
               f"{info['timestamp'][:10]} · {info['arcs']:,} directed street segments · "
               f"{g.graph['profile'].title()} traffic model")


def inspect_routes(g):
    attribution(g)
    roads=network(g.graph["profile"])
    with st.expander("Street directions and GIS export"):
        selected=st.selectbox("Inspect a corridor",list(g.edges)+[(b,a) for a,b in g.edges],
                         format_func=lambda e:f"{e[0]} → {e[1]}",key="inspect_corridor",index=None,placeholder="Choose a direction")
        a,b=selected or next(iter(g.edges))
        st.markdown(f"**{a} → {b}**")
        route=roads["routes"][a][b]
        st.caption(f"{route['km']:.1f} km · {route['seconds']/60:.1f} min in this direction · "
                   f"{g[a][b]['minutes']} min shared planning time · "
                   +("Closed in scenario" if g[a][b]["closed"] else "Open in scenario"))
        st.dataframe(pd.DataFrame(route["steps"],columns=["Street","km","Seconds"]),hide_index=True)
        st.download_button("Export street routes",geojson(g),"waterloo.geojson","application/geo+json")


def geojson(g):
    roads=network(g.graph["profile"])
    features=[]
    for u,v in g.edges:
        for x,y in ((u,v),(v,u)):
            leg=roads["routes"][x][y]
            features.append(dict(type="Feature",properties=dict(origin=x,destination=y,
                km=leg["km"],seconds=leg["seconds"],closed=g[x][y]["closed"],profile=g.graph["profile"]),
                geometry=dict(type="LineString",coordinates=[p[:2] for p in leg["points"]])))
    data=dict(type="FeatureCollection",features=features,
              attribution="© OpenStreetMap contributors, ODbL 1.0 https://www.openstreetmap.org/copyright")
    return json.dumps(data)
