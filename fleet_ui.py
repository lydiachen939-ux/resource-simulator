import pandas as pd
import streamlit as st

from simulation import simulate


def dashboard(graph, settings):
    st.title("Fleet simulation")
    st.caption("Simulated incident · Six-hour dispatch rounds · Whole packages")
    stochastic = st.toggle("Stochastic MILP",key="rolling")
    samples, equity = 3, 0
    if stochastic:
        samples = st.slider("Forecast futures per dispatch",2,8,3)
        equity = st.slider("Penalty for worst-town shortfall",0,1000000,0,50000)
        st.caption("Each round solves for two periods, dispatches only the first and replans from observed conditions. The final round uses current demand alone.")
    with st.form("simulation"):
        a,b,c = st.columns(3)
        hours = a.selectbox("Duration (hours)", [12,24,48,72], index=3)
        fleet = b.slider("Trucks per warehouse",1,4,2)
        payload = c.slider("Payload per truck (kg)",100,2000,600,100)
        disruption = a.slider("Closure chance per update (%)",0,100,10)
        refill = b.slider("Restock every 12 h (% of initial stock)",0,100,25)
        model = c.selectbox("Next six hours of demand",["Moving average","Last observation"])
        reroute = st.checkbox("Reroute at blocked roads",value=True)
        hourly = st.checkbox("Update roads hourly instead of every six hours",key="hourly")
        st.caption("Closure probability applies at each road update. Trucks finish the current edge before checking the next one.")
        run = st.form_submit_button("Run simulation",type="primary",key="run_fleet")
    args = (hours,fleet,payload,disruption,refill,model,reroute,hourly,stochastic,samples,equity)
    if run:
        with st.spinner("Optimizing dispatches and simulating trips…",show_time=True):
            st.session_state.result = (settings,args,simulate(graph,settings[0],*args[:6],reroute=reroute,hourly=hourly,policy="Stochastic MILP" if stochastic else "MILP",samples=samples,equity=equity,budget=3000 if stochastic else 1500))
    if "result" not in st.session_state or st.session_state.result[0] != settings:
        st.info("Run a simulation with the current region to see deliveries, forecasts and road events.")
        return
    _,params,(history,events,forecasts,rounds) = st.session_state.result
    st.caption(f"Last run · {params[0]} h · {params[1]} trucks per warehouse · {params[2]} kg each · {params[3]}% closures · {params[4]}% restock · {params[5]} · Rerouting {params[6]} · Hourly updates {params[7]}")
    if params[8]:
        st.caption(f"Stochastic MILP · {params[9]} futures per lookahead · Equity penalty {params[10]:,}")
    else:
        st.caption("Single-period MILP")
    timeline = pd.DataFrame(history).set_index("hour")
    final = history[-1]
    for col,label,value in zip(st.columns(4),["Delivered coverage","Delivered units","In transit","Warehouse stock"],
            [f"{final['delivered']/final['demand']:.1%}",final["delivered"],final["in_transit"],final["stock"]]):
        col.metric(label,value,border=True)
    if any(r["status"] == "No solution returned" for r in rounds):
        st.warning("Some rounds returned no solution. No trucks left in those rounds.")
    overview, forecast, log = st.tabs(["Operations","Demand forecast","Event log"])
    with overview:
        st.line_chart(timeline[["demand","delivered"]],x_label="Hour",y_label="Cumulative units",
                      alt="Cumulative requests compared with completed deliveries at six-hour intervals")
        st.dataframe(timeline,alt="End of round stock, cargo, busy trucks and closed roads")
        st.subheader("Dispatch decisions")
        st.caption(f"Feasible means a valid plan without proof of optimality within {3 if params[8] else 1.5} seconds.")
        st.dataframe(pd.DataFrame(rounds),hide_index=True,alt="Solver status and trips by dispatch hour")
    with forecast:
        data = pd.DataFrame(forecasts)
        error = data.predicted - data.actual
        st.metric("Mean absolute error per community and resource",f"{error.abs().mean():.2f} units")
        st.caption("Four synthetic historical observations initialize each series. Higher expected demand raises dispatch priority for outstanding orders.")
        totals = data.groupby("hour")[["predicted","actual"]].sum()
        st.line_chart(totals,x_label="Hour",y_label="New units requested",
                      alt="Predicted and observed new requests summed across communities")
        st.dataframe(data,hide_index=True,alt="Forecast and observed requests by town and resource")
        st.download_button("Export forecasts",data.to_csv(index=False),"forecasts.csv")
    with log:
        if events:
            frame = pd.DataFrame(events)
            st.dataframe(frame,hide_index=True,alt="Chronological trips, road changes and resupply events")
            st.download_button("Export events",frame.to_csv(index=False),"events.csv")
        else:
            st.info("No transport, replenishment or road events occurred.")



