import pandas as pd
import plotly.express as px
import streamlit as st
from planning import frontier, futures


def planner(graph,settings):
    st.title("Stochastic planning")
    if st.toggle("Multi-stop fleet frontier",key="tour_mode"):
        from tour_ui import dashboard
        dashboard(graph,settings)
        return
    if st.toggle("Use trucks and whole packages",key="integer_mode"):
        from stochastic_ui import fleet_plan
        fleet_plan(graph,settings)
        return
    st.caption("Two periods · Divisible supplies · One immediate plan shared by all sampled futures")
    with st.form("strategy"):
        a,b,c,d = st.columns(4)
        n = a.slider("Possible futures",2,20,6)
        growth = b.slider("Maximum new demand (%)",0,150,60,5)
        closure = c.slider("Additional closure risk (%)",0,100,15,5)
        points = d.slider("Frontier samples",2,15,7)
        run = st.form_submit_button("Build frontier",type="primary",key="solve_plan")
    st.write("Ship against current requests now. Once new demand and road closures are known, allocate the remaining warehouse stock. Each period has its own road capacity.")
    if run:
        with st.spinner("Solving shared decisions and future allocations…"):
            solutions = frontier(graph,futures(graph,settings[0],n,growth,closure),points)
            st.session_state.frontier = (settings,(n,growth,closure,points),solutions)
    if "frontier" not in st.session_state or st.session_state.frontier[0]!=settings:
        return
    _,params,solutions = st.session_state.frontier
    st.subheader("Pareto frontier")
    st.caption(f"Last solve · {params[0]} equally likely futures · Up to {params[1]}% new demand · {params[2]}% closure risk · {params[3]} requested samples")
    table = pd.DataFrame([{k:v for k,v in p.items() if k not in ("plans","outcomes")} for p in solutions])
    table.insert(0,"plan",range(1,len(table)+1))
    if len(table)==1:
        st.info("One plan attains both objectives. Check for isolated towns or try changing stock and road settings.")
    fig = px.line(table,x="worst",y="loss",markers=True,text="plan",hover_data=["transport","coverage"],
                  labels={"worst":"Mean worst-town coverage (%) → higher","loss":"Expected loss · lower is better"})
    fig.update_traces(textposition="top center")
    st.plotly_chart(fig,alt="Sampled trade-offs between expected loss and average minimum town coverage")
    st.caption("Loss combines transport cost, final priority-weighted shortages and a 20% penalty for requests deferred beyond the first period. Equity averages each future’s lowest town coverage, including isolated towns.")
    choice = st.selectbox("Inspect plan",list(range(1,len(table)+1)),key="chosen_plan")
    selected = solutions[choice-1]
    a,b,c,d = st.columns(4)
    a.metric("Ship now",f"{selected['immediate']:,.1f}")
    b.metric("Mean coverage",f"{selected['coverage']:.1f}%")
    c.metric("Mean worst town",f"{selected['worst']:.1f}%")
    d.metric("Expected transport",f"${selected['transport']:,.2f}")
    frame = pd.DataFrame(selected["plans"],columns=["future","warehouse","town","item","route","units"])
    first,later,results = st.tabs(["Ship now","Future shipments","Compare plans"])
    with first:
        st.dataframe(frame[frame.future==0].drop(columns="future"),hide_index=True,alt="Shared first-period shipments")
    with later:
        st.dataframe(pd.DataFrame(selected["outcomes"]),hide_index=True,alt="Demand, shortages and coverage per future")
        index = st.selectbox("Future",list(range(1,params[0]+1)))
        st.dataframe(frame[frame.future==index],hide_index=True,alt="Additional shipments after demand and road changes")
    with results:
        st.dataframe(table,hide_index=True,alt="Loss, transport and service outcomes across frontier plans")
    st.caption("In the shipment export, future 0 is the shared first period. Combine it with just one future.")
    left,right = st.columns(2)
    left.download_button("Export frontier",table.to_csv(index=False),"frontier.csv")
    right.download_button("Export selected shipments",frame.to_csv(index=False),f"plan-{choice}.csv")
