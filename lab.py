import plotly.express as px
import streamlit as st

from experiments import FACTORS, levels, experiment, summarize


def lab(settings):
    st.title("Monte Carlo experiments")
    st.caption("Simulated incidents · Matched random seeds · One factor varied at a time")
    mode = st.radio("Benchmark", ["Static allocation","Fleet deliveries"], horizontal=True,key="bench")
    fleet = mode == "Fleet deliveries"
    a,b,c = st.columns(3)
    factor = a.selectbox("Sensitivity factor", list(FACTORS))
    count = b.number_input("Trials per level",2,1000,3 if fleet else 10,key=f"count_{fleet}")
    threshold = c.slider("Coverage target (%)", 0,100,75)
    hours,trucks,payload = 12,1,600
    if fleet:
        a,b,c = st.columns(3)
        hours = a.selectbox("Hours",[12,24,48,72])
        trucks = b.slider("Trucks per warehouse",1,4,1)
        payload = c.slider("Truck payload (kg)",100,2000,600,100)
        st.caption("Fleet greedy, MILP and Fair MILP share whole-package and vehicle limits. Each solver gets 0.5 seconds per round. Closure chance is 10% per round and restock is 25% every 12 hours.")
    else:
        st.caption("Greedy, LP and Fair LP share fastest open routes, divisible units and road limits.")
    values = levels(settings,factor)
    base = settings[FACTORS[factor][0]]
    args = (settings,count,factor,fleet,hours,trucks,payload)
    st.write(f"**{count*len(values)*3:,} runs** · Seeds {settings[0]}–{settings[0]+count-1} · {factor} at {', '.join(map(str,values))} · Baseline {base}")
    if st.button("Run experiments",type="primary",key="run_lab"):
        bar = st.progress(0,text="Running matched trials")
        data = experiment(*args,progress=lambda x: bar.progress(x))
        bar.empty()
        st.session_state.study = (args,data)
    if "study" not in st.session_state or st.session_state.study[0] != args:
        st.info("Run the experiment to compare service, equity, cost and runtime.")
        return
    data = st.session_state.study[1]
    summary = summarize(data,base,threshold)
    baseline = summary[summary.level == base]
    if data.missed.sum():
        st.warning(f"{data.missed.sum()} solver rounds returned no plan. These rounds dispatched no trucks and are included in results.")
    st.subheader("Baseline coverage")
    for col,row in zip(st.columns(3),baseline.itertuples()):
        with col.container(border=True):
            st.metric(str(row.method),f"{row.coverage:.1f}%")
            st.caption(f"95% CI {row.low:.1f}–{row.high:.1f}% · Worst town {row.worst:.1f}%")
    st.caption("Intervals use Student’s t distribution for mean coverage. Small samples can produce wide intervals beyond 0–100%.")
    compare,sensitivity,raw = st.tabs(["Benchmark","Sensitivity","Trial data"])
    with compare:
        fig = px.box(data[data.level == base],x="method",y="coverage",points="all",
                     labels={"coverage":"Coverage (%)","method":"Algorithm"},hover_data=["seed"])
        st.plotly_chart(fig,alt="Baseline coverage spread and individual seed results by algorithm")
        st.dataframe(baseline.drop(columns=["level","change"]).round(3),hide_index=True,
                     alt="Baseline means, solver counts and coverage target risk")
        st.caption(f"Risk is the percentage of runs below {threshold}% coverage. Worst is mean minimum town coverage, including isolated towns. Gini measures inequality across town coverage rates (zero for equal or all-zero service).")
        st.caption("Objective sums transport cost and weighted unmet demand. Seconds measure mean runtime excluding scenario generation. Limited and missed count solver rounds without proof of optimality and without a plan, respectively.")
    with sensitivity:
        metric = st.selectbox("Outcome",["coverage","worst","gini","cost","risk","seconds","objective"])
        fig = px.line(summary,x="level",y=metric,color="method",symbol="method",markers=True,
                      labels={"level":factor,"method":"Algorithm"})
        fig.update_xaxes(tickvals=values)
        st.plotly_chart(fig,alt=f"Mean {metric} across {factor} levels for each algorithm")
        st.caption("Change is the mean paired difference in coverage from baseline in percentage points.")
        st.dataframe(summary.round(3),hide_index=True,alt="Outcomes and paired coverage changes by factor level")
    with raw:
        st.dataframe(data,hide_index=True,alt="Per-seed costs, coverage, equity and solver results")
    a,b = st.columns(2)
    for col,frame,name in [(a,summary,"summary"),(b,data,"trials")]:
        export = frame.assign(factor=factor,baseline=base,target=threshold,warehouses=settings[1],
                              communities=settings[2],affected_per_1000=settings[6],traffic_profile=settings[7],stock_pct=settings[3],closure_pct=settings[4],
                              road_kg=settings[5],hours=hours if fleet else 0,trucks=trucks if fleet else 0,
                              payload=payload if fleet else 0)
        col.download_button(f"Download {name} CSV",export.to_csv(index=False),f"aegis-{name}.csv")
    st.caption("Fair LP maximizes minimum reachable town coverage before minimizing cost plus shortages. Fair MILP rewards progress toward 25%, 50% and 75% town coverage, including en route cargo in planning. Fleet scores count completed deliveries only.")
