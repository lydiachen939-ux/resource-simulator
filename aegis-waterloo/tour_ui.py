from math import perm
import pandas as pd
import plotly.express as px
import streamlit as st

from multistage import tree, frontier, replay


def dashboard(graph,settings):
    st.caption("Multi-stage fleet planning · Shared dispatches until future conditions diverge")
    a,b,c = st.columns(3)
    periods = a.slider("Six-hour periods",2,4,3)
    fleet = b.slider("Trucks per warehouse",1,3,1)
    payload = c.slider("Truck capacity (kg)",100,2000,600,100)
    stops = a.slider("Maximum delivery stops",1,3,2)
    search = b.selectbox("Next stop candidates",["Nearest","Nearest two","All orders"])
    solver = c.selectbox("Solver",["CP-SAT","SCIP"])
    growth = a.slider("Maximum new demand per period (%)",0,100,30,5)
    closure = b.slider("Closure probability per period (%)",0,100,10,5)
    refill = c.slider("Restock at hour 12 (%)",0,100,25,5)
    points = a.slider("Frontier samples",2,10,4)
    seconds = b.selectbox("Seconds per solve",[1,3,5,15,30],index=1)
    breadth = {"Nearest":1,"Nearest two":2,"All orders":0}[search]
    towns = settings[2]
    candidates = sum(perm(towns,j) if not breadth else towns*breadth**(j-1) for j in range(1,stops+1))
    limit = candidates*settings[1]*fleet*(2**periods-1)
    st.write(f"**{periods*6} hours** · {2**(periods-1)} possible futures · Up to {points+1} solves")
    st.caption("Each round trip must fit six hours, including 15 minutes per stop. All first stops are considered. Subsequent choices use the selected search. CP-SAT measures equity in basis points. SCIP uses a continuous equity variable.")
    if limit>14000:
        st.warning(f"This search could build {limit:,} tour choices. Reduce the stop search, fleet, network or horizon to stay within the interactive limit of 14,000 choices.")
        return
    args = (settings,periods,fleet,payload,stops,breadth,solver,growth,closure,refill,points,seconds)
    if st.button("Build fleet frontier",type="primary",key="solve_tours"):
        states = tree(graph,settings[0],periods,growth,closure)
        bar = st.progress(0,text="Optimizing shared routes and conditional dispatches")
        plans,attempts = frontier(states,fleet,payload,stops,breadth,refill,points,seconds,
                                  bar.progress,backend="SAT" if solver=="CP-SAT" else "SCIP")
        runs = [replay(states,p,fleet,payload,refill) for p in plans]
        bar.empty()
        st.session_state.tour_results = (args,plans,attempts,runs)
    if "tour_results" not in st.session_state or st.session_state.tour_results[0]!=args:
        return
    _,plans,attempts,runs = st.session_state.tour_results
    with st.expander("Solver diagnostics",expanded=not bool(plans)):
        st.dataframe(pd.DataFrame(attempts),hide_index=True,alt="Goal, minimum coverage and termination status per solve")
        st.caption("Bounds are lower bounds in loss units or upper bounds in coverage percent, according to the objective.")
    if not plans:
        st.warning("No feasible plan returned. Increase the time limit or reduce the search.")
        return
    st.subheader("Sampled Pareto frontier")
    if any(a["status"]!="Optimal" for a in attempts):
        st.info("Approximate frontier. Some solves ended without proof of optimality. Only nondominated plans among the solutions found are shown.")
    table = pd.DataFrame([dict(plan=i+1,loss=p["loss"],worst=p["worst"],status=p["status"],
        coverage=pd.DataFrame(runs[i][2]).coverage.mean(),transport=pd.DataFrame(runs[i][2]).transport.mean())
        for i,p in enumerate(plans)])
    st.caption("Minimize expected transport and weighted shortage loss while maximizing the mean minimum town coverage across futures. Each intermediate shortage costs 20% of the final penalty.")
    if len(table)>1:
        fig = px.scatter(table,x="worst",y="loss",text="plan",hover_data=["coverage","transport"],
                         labels={"worst":"Mean worst-town coverage (%)","loss":"Expected loss"})
        fig.update_traces(textposition="top center",marker_size=11)
        st.plotly_chart(fig,alt="Discrete plans showing the cost of improving worst-town service")
    else:
        st.info("Only one nondominated plan was found for this search and time limit.")
    st.dataframe(table,hide_index=True,alt="Candidate plans with expected loss, equity and simulated coverage")
    choice = st.selectbox("Inspect fleet plan",list(table.plan))
    if choice is None:
        return
    rows,logs,outcomes = runs[int(choice)-1]
    st.dataframe(pd.DataFrame(outcomes),hide_index=True,alt="Completed deliveries and returns by simulated branch")
    leaf = st.selectbox("Scenario history",[o["branch"] for o in outcomes])
    st.caption("R is the shared first dispatch. Each digit selects the next observed branch. Load is the weight leaving on that leg. Resource columns show quantities unloaded at its destination.")
    manifest = pd.DataFrame(rows,columns=["node","hour","truck","leg","path","destination","load_kg","Food","Water","Medical"])
    events = pd.DataFrame(logs,columns=["branch","minute","event","vehicle","location","units","kg"])
    st.dataframe(manifest[manifest.node.map(leaf.startswith).astype(bool)],hide_index=True,alt="Ordered truck routes with decreasing cargo weight")
    st.dataframe(events[events.branch==leaf],hide_index=True,alt="Simulated road changes, deliveries and truck returns")
    for col,(name,frame) in zip(st.columns(4),[("frontier",table),("tours",manifest),("events",events),("outcomes",pd.DataFrame(outcomes))]):
        col.download_button(f"Export {name}",frame.to_csv(index=False),f"fleet-{name}.csv")

