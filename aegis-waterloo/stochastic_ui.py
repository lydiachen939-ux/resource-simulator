import pandas as pd
import streamlit as st

from planning import futures
from stochastic_fleet import evaluate


def fleet_plan(graph,settings):
    st.caption("Two six-hour dispatches · Whole packages · One shared first dispatch")
    with st.form("integer_strategy"):
        a,b,c = st.columns(3)
        fleet = a.slider("Trucks per warehouse",1,4,1)
        payload = b.slider("Truck payload (kg)",100,2000,600,100)
        n = c.slider("Possible futures",2,12,3)
        growth = a.slider("Maximum new demand (%)",0,150,60,5)
        closure = b.slider("Additional closure risk (%)",0,100,15,5)
        seconds = c.selectbox("Solver time limit (seconds)",[2,5,15,30],index=1)
        equity = st.slider("Penalty for worst-town shortfall",0,1000000,0,50000,
                           help="A 10 percentage point improvement reduces loss by 10% of this penalty.")
        run = st.form_submit_button("Optimize and simulate",type="primary",key="solve_integer")
    st.write("Each truck visits one town per round and unloads for 15 minutes. Only trucks back by hour six can leave again. SimPy replays each future with its own second dispatch.")
    args = (settings,fleet,payload,n,growth,closure,seconds,equity)
    if run:
        with st.spinner("Solving the joint model and replaying every future…",show_time=True):
            result = evaluate(graph,futures(graph,settings[0],n,growth,closure),fleet,payload,seconds*1000,equity)
            st.session_state.integer_plan = (args,result)
    if "integer_plan" not in st.session_state or st.session_state.integer_plan[0]!=args:
        return
    result = st.session_state.integer_plan[1]
    if result["loss"] is None:
        st.warning("No feasible plan returned within the limit. Increase solver time or reduce the number of futures.")
        return
    outcomes = pd.DataFrame(result["outcomes"])
    manifest = pd.DataFrame(result["manifest"],columns=["future","truck","town","route","kg","Food","Water","Medical"])
    events = pd.DataFrame(result["logs"],columns=["future","minute","event","vehicle","location","units","kg"])
    loss,bound = result["loss"],result["bound"]
    gap = max(0,loss-bound)/max(abs(loss),1e-9)
    st.subheader("Simulated deliveries")
    st.caption(f"{result['status']} · Expected loss {loss:,.1f} · Lower bound {bound:,.1f} · Relative gap {gap:.2%}")
    if result["status"]=="Feasible":
        st.info("The solver returned a valid plan without proving optimality.")
    a,b,c = st.columns(3)
    a.metric("First dispatch",f"{len(result['trips'][0])} trucks")
    b.metric("Mean coverage",f"{outcomes.coverage.mean():.1f}%")
    c.metric("Mean worst town",f"{outcomes.worst.mean():.1f}%")
    st.dataframe(outcomes,hide_index=True,alt="Simulated coverage, remaining stock and transport costs by future")
    st.subheader("Shared first dispatch")
    st.dataframe(manifest[manifest.future==0].drop(columns="future"),hide_index=True,alt="Trucks and packages dispatched at hour zero")
    i = st.selectbox("Inspect future",list(range(1,n+1)))
    st.subheader("Second dispatch")
    st.dataframe(manifest[manifest.future==i],hide_index=True,alt="Conditional truck assignments at hour six")
    st.dataframe(events[events.future==i],hide_index=True,alt="SimPy departures, arrivals, closures and returns")
    st.caption("Future 0 in the manifest is shared. Combine it with one future only. Loss includes transport, priority-weighted final shortages, a 20% delay penalty and the selected equity penalty.")
    for col,(name,frame) in zip(st.columns(3),[("manifest",manifest),("outcomes",outcomes),("events",events)]):
        col.download_button(f"Export {name}",frame.to_csv(index=False),f"fleet-{name}.csv")
