"""Interactive controls and timed rendering for the live SimPy environment."""
from time import monotonic

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from live_fleet import LiveFleet, exchange_demo, group_demo, parallel_demo


def fleet_map(run):
    g = run.graph
    if "osm" in g.graph:
        from street_map import street_map
        return street_map(g,{},run)
    fig = go.Figure()
    for closed,label,color,dash in [(False,"Open","#8da3b4","solid"),(True,"Closed","#e35b42","dot")]:
        x,y = [],[]
        for a,b,d in g.edges(data=True):
            if d["closed"]==closed:
                for n in (a,b):
                    u,v = g.nodes[n]["pos"]
                    x.append(u)
                    y.append(v)
                x.append(None)
                y.append(None)
        fig.add_scatter(x=x,y=y,name=label,mode="lines",line=dict(color=color,dash=dash,width=2),
                        hoverinfo="skip")
    for key,name,symbol,color in [("stock","Warehouse","square","#3866cb"),("demand","Town","circle","#cf9224")]:
        names = [n for n,d in g.nodes(data=True) if key in d]
        x,y = zip(*(g.nodes[n]["pos"] for n in names))
        fig.add_scatter(x=x,y=y,name=name,text=names,textposition="top center",mode="markers+text",
                        marker=dict(symbol=symbol,color=color,size=12),hoverinfo="text")
    for v,state in run.vehicles.items():
        if state["status"] in ("Driving","Returning","Relief","Rendezvous"):
            line = [run.position(v)]+[g.nodes[n]["pos"] for n in state["path"][1:]]
            x,y = zip(*line)
            fig.add_scatter(x=x,y=y,mode="lines",line=dict(color="#039882",width=4),
                            showlegend=False,hoverinfo="skip")
    sites = sorted({m["node"] for m in run.meetings if m["id"] in run.pending})
    if sites:
        x,y = zip(*(g.nodes[n]["pos"] for n in sites))
        fig.add_scatter(x=x,y=y,mode="markers+text",text=sites,textposition="top center",
                        name="Meeting",marker=dict(symbol="star-open",size=26,color="#c74b91",line_width=2))
    names = list(run.vehicles)
    x,y = zip(*(run.position(v) for v in names))
    fig.add_scatter(x=x,y=y,name="Truck",mode="markers",marker=dict(symbol="diamond",size=15,
                    color="#008873",line=dict(width=1.5,color="white")),
                    text=[f"{v} · {s['status']} · {s['kg']} kg" for v,s in run.vehicles.items()],
                    hoverinfo="text")
    fig.update_layout(height=400,margin=dict(l=10,r=10,t=20,b=5),uirevision="live",
                      xaxis=dict(visible=False,range=[-5,105]),yaxis=dict(visible=False,range=[-5,78]),
                      legend=dict(orientation="h"))
    return fig


def panel(run):
    st.progress(run.now/run.end,text=f"Hour {run.now//60:02d}:{run.now%60:02d} of {run.end//60} · "
                +("Complete" if run.now==run.end else "Running" if st.session_state.playing else "Paused"))
    for col,label,value in zip(st.columns(4),["Delivered coverage","Cargo units","Trucks away","Travel cost"],
            [f"{run.delivered.total()/run.demand.total():.1%}",run.transit.total(),
             f"{len(run.home)-len(run.idle)} / {len(run.home)}",f"${run.cost:,.2f}"]):
        col.metric(label,value,border=True)
    if run.decisions[-1]["status"]=="No incumbent":
        st.warning("No plan returned this round. Active tours continue. Try a longer solve time on the next run.")
    left,right = st.columns([1.6,1])
    with left:
        st.plotly_chart(fleet_map(run),key="live_map",config={"displaylogo":False,"scrollZoom":True},
                        alt="Current truck locations, next legs and road closures. Truck status appears alongside.")
        if "osm" in run.graph.graph:
            from street_map import attribution
            attribution(run.graph)
    with right:
        st.subheader("Fleet status")
        rows = []
        for truck,s in run.vehicles.items():
            loc = s["node"]
            if s["status"] in ("Driving","Returning","Relief","Rendezvous"):
                loc += " → "+s["path"][1]
            rows.append(dict(truck=truck,status=s["status"],location=loc,kg=s["kg"],
                             remaining=" → ".join(s["stops"])))
        st.dataframe(pd.DataFrame(rows),hide_index=True,alt="Current road, remaining cargo and stops by truck")
        st.caption("Green lines show active legs. Deliveries count after 15 minutes of unloading. A truck must return before reassignment.")
    events,dispatch,loads,ledger = st.tabs(["Events","Replanning","Manifest","Resource balances"])
    with events:
        data = pd.DataFrame(run.events)
        st.dataframe(data.iloc[::-1],hide_index=True,height=260,alt="Most recent vehicle and road events first")
        st.download_button("Export events",data.to_csv(index=False),"live-events.csv",on_click="ignore")
    with dispatch:
        st.dataframe(pd.DataFrame(run.decisions),hide_index=True,alt="Dispatch times, available fleet and solver status")
        st.caption("Feasible means the solver found a valid plan without proving optimality. Forecasts shorten near the end of the run.")
    with loads:
        st.caption("Original departure loads. See Events for later changes to delivery order and truck assignments.")
        frame = pd.DataFrame(run.manifest,columns=["minute","truck","stop","town","load_kg","Food","Water","Medical"])
        st.dataframe(frame,hide_index=True,alt="Ordered stops with packages loaded for each town")
        st.download_button("Export manifest",frame.to_csv(index=False),"live-manifest.csv",on_click="ignore")
    with ledger:
        totals = [dict(town=t,item=r,demand=q,delivered=run.delivered[t,r],in_transit=run.transit[t,r],
                       unassigned=q-run.delivered[t,r]-run.transit[t,r]) for (t,r),q in run.demand.items()]
        st.dataframe(pd.DataFrame(totals),hide_index=True,alt="Demand and assigned units by town")
        st.dataframe(pd.DataFrame([dict(warehouse=h,item=r,stock=q) for (h,r),q in run.stock.items()]),
                     hide_index=True,alt="Warehouse stock after loading and restocking")


def edit_meeting(run,number):
    p = run.pending[number]
    with st.expander("Participants and packages",expanded=True):
        if p["record"]["status"]=="Transferring":
            st.caption("Exchange underway. You can revise this group now. Completed batches stay recorded and the optimizer uses current onboard quantities.")
        if number in run.updates:
            st.info("Checking new assignments. This meeting’s handoffs pause while the rest of the fleet continues.")
            return
        st.caption("A departing truck keeps its current cargo. Joining trucks bring their undelivered orders. Changes apply together after validation.")
        version = f"{number}_{p['record']['changes']}_{p['record']['trucks']}"
        members = st.multiselect("Meeting participants",run.eligible_members(number),
                                 default=list(p["plans"]),key="members_"+version)
        if len(members)<2:
            st.warning("Choose at least two trucks.")
            return
        assigned = []
        for v,(_,legs,packs) in p["plans"].items():
            for leg,pack in zip(legs,packs):
                assigned.append(dict(truck=v,town=leg[-1],**pack))
        planned,current = st.tabs(["Planned after exchange","Onboard now"])
        with planned:
            st.dataframe(pd.DataFrame(assigned),hide_index=True,alt="Planned loads after the meeting by truck, town and resource")
        with current:
            loads = [dict(truck=v,town=t,**cargo) for v,orders in p["original"].items() for t,cargo in orders.items()]
            st.dataframe(pd.DataFrame(loads),hide_index=True,alt="Current package custody by truck and town")
        pin = None
        if st.checkbox("Set an exact package quantity",key="pin_"+version):
            candidates,_ = run.snapshot()
            available = {}
            for v in members:
                for town,pack in p["original"].get(v,candidates.get(v,{}).get("stops",{})).items():
                    for item,q in pack.items():
                        if q:
                            available[town,item] = available.get((town,item),0)+q
            if not available:
                st.warning("Select at least one truck carrying cargo.")
                return
            a,b,c = st.columns(3)
            vehicle = a.selectbox("Receiving truck",members)
            town,item = b.selectbox("Destination and item",list(available),format_func=lambda x:" · ".join(x))
            qty = c.number_input("Assigned units",0,available[town,item],1)
            pin = (vehicle,town,item,qty)
            st.caption("This sets the truck’s final quantity for that town and item. Other quantities are optimized.")
        if st.button("Apply and rebalance",key="rebalance",type="primary"):
            if run.update_meeting(number,members,pin):
                st.rerun()
            else:
                st.warning("Unable to start this revision. Check participant availability.")


def dashboard(graph,settings):
    st.title("Live fleet")
    st.caption("Simulated incident · Rolling multi-stop dispatch · Hourly road updates")
    state = st.session_state
    with st.expander("Run settings",expanded="live_run" not in state):
        with st.form("live_setup"):
            a,b,c,d = st.columns(4)
            hours = a.selectbox("Duration (hours)",[12,24,48,72],index=1)
            fleet = b.slider("Trucks per warehouse",1,3,2)
            payload = c.slider("Payload (kg)",100,2000,600,100)
            stops = d.slider("Stops per tour (max)",1,3,2)
            depth = a.slider("Lookahead periods",1,3,2)
            closure = b.slider("Hourly closure risk (%)",0,100,5)
            refill = c.slider("Restock every 12 h (%)",0,100,25)
            patience = a.slider("Meeting delay tolerance (min)",15,180,90,15)
            seconds = d.selectbox("Seconds per solve",[1,2,5,10],index=1)
            rate = b.number_input("Shared packages per minute",1,10000,100)
            auto = st.checkbox("Autonomous fleet optimization",value=True,key="auto_fleet",
                               help="Review driving and waiting trucks every 15 simulated minutes and after road changes. Loaded trucks can exchange whole packages at a jointly selected meeting point. Idle trucks can also collect packages.")
            reserve = st.checkbox("Keep one truck per warehouse available for relief",value=True,
                                  help="Applies when each warehouse has at least two trucks.")
            start = st.form_submit_button("Start new run",type="primary",key="start_live")
        st.caption("Start new run uses the sidebar network. The following demos use fictional test networks.")
        demo = st.button("Start exchange demo",key="demo_exchange",
                         help="Replace the current run with a six-hour scenario starting from two loaded trucks.")
        multi = st.button("Start three-truck demo",key="group_demo",
                          help="Replace this run with three loaded trucks and two alternative junctions.")
        col,button = st.columns(2,vertical_alignment="bottom")
        size = col.selectbox("Loaded demo trucks",[6,8,10,12])
        large = button.button("Start large fleet demo",key="large_demo",width="stretch",
                              help="Replace the current run with a large group and two standby trucks.")
        parallel = st.button("Start simultaneous meetings demo",key="parallel_demo",
                             help="Replace the current run with two meetings that share two handling slots per minute.")
    if parallel:
        if "live_run" in state:
            state.live_run[1].close()
        state.live_run = ("parallel",parallel_demo())
        state.playing = False
        state.fraction = 0.
    if large:
        if "live_run" in state:
            state.live_run[1].close()
        with st.spinner("Selecting meeting groups and balancing cargo…"):
            state.live_run = ("large",group_demo(True,size,True))
        state.playing = False
        state.fraction = 0.
    if multi:
        if "live_run" in state:
            state.live_run[1].close()
        state.live_run = ("group",group_demo())
        state.playing = False
        state.fraction = 0.
    if demo:
        if "live_run" in state:
            state.live_run[1].close()
        state.live_run = (None,exchange_demo())
        state.playing = False
        state.fraction = 0.
    if start:
        if "live_run" in state:
            state.live_run[1].close()
        run = LiveFleet(graph,settings[0],hours,fleet,payload,stops,depth,closure,refill,seconds,
                        background=True,reserve=reserve,autonomous=auto,handling_rate=rate)
        run.patience = patience
        run.advance(0)
        state.live_run = (settings,run)
        state.playing = False
        state.fraction = 0.
    if "live_run" not in state:
        st.info("Start a run to inspect the first dispatch. Press Play or step through the simulation.")
        return
    original,run = state.live_run
    if original=="parallel":
        st.info("Two simultaneous exchanges · Step 15 minutes twice. Both groups share a budget of two packages per minute. Select a meeting to change its membership while transfers are in progress.")
    elif original=="large":
        st.info("Large fleet demo · Two standby trucks can join a meeting. Edit participants and packages below or report a 180-minute delay to test automatic replacement.")
    elif original=="group":
        st.info("Three-truck demo · Close M – J1 before starting the clock to test the backup site. The three trucks carry 27 food packages.")
    elif original is None:
        st.info("Exchange demo · Two preset routes start with 18 food packages. The optimizer chooses the meeting and quantities. Step three times to see the completed exchange.")
    elif original!=settings:
        st.warning("The active run retains its original region. Start a new run to apply the sidebar changes.")
    st.caption(f"Seed {run.seed} · {run.payload} kg · Up to {run.stops} stops · {run.lookahead} periods ahead · {run.closure}% hourly closure risk · {run.refill}% restock")
    a,b,c,d = st.columns(4,vertical_alignment="bottom")
    finished = run.now==run.end
    if a.button("Pause" if state.playing else "Play",key="play_live",disabled=finished,width="stretch"):
        state.playing = not state.playing
        state.last_tick = monotonic()
    if b.button("Step 15 min",key="step_live",disabled=finished or state.playing,width="stretch"):
        run.advance(15)
    if c.button("Next dispatch",key="next_live",disabled=finished or state.playing,width="stretch"):
        run.advance(360-run.now%360)
    if st.button("Step 1 min",key="minute_live",disabled=run.now==run.end or state.playing):
        run.advance(1)
    speed = d.selectbox("Simulated time per second",[1/60,1,5,15,60],index=2,
                        format_func=lambda v:"Real time" if v<1 else f"{v} min")
    @st.fragment(run_every=1 if state.playing or run.optimizing else None)
    def tick():
        run.poll()
        if state.playing:
            elapsed = monotonic()-state.last_tick
            state.fraction += elapsed*speed
            minutes = int(state.fraction)
            state.fraction -= minutes
            if minutes:
                run.advance(minutes)
            state.last_tick = monotonic()
            if run.now==run.end:
                state.playing = False
                st.rerun()
        if run.optimizing:
            st.caption(f"Background optimization · Dispatch jobs {int(run.job is not None)} · Stop orders {len(run.routes)} · Fleet review {int(run.fleet_job is not None)}")
        else:
            st.caption("Optimizer idle · New dispatches every six simulated hours")
        a,b = st.columns([3,1],vertical_alignment="bottom")
        a.caption(f"Fleet reviews · {'Automatic every 15 min' if run.autonomous else 'Manual'} · {len(run.reviews)} completed · {len(run.handoffs)} active handoffs")
        if b.button("Optimize fleet now",key="review_fleet",disabled=bool(run.fleet_job) or run.now==run.end):
            run.review()
            if not run.fleet_job:
                st.info("No eligible moving or waiting trucks at this minute.")
            else:
                st.rerun()
        x,y = st.columns([3,1],vertical_alignment="bottom")
        roads = {f"{a} – {b}":(a,b) for a,b in run.graph.edges}
        selected = x.selectbox("Manual road change",list(roads),key="live_road")
        edge = roads[selected]
        action = "Reopen road" if run.graph.edges[edge]["closed"] else "Close road"
        if y.button(action,key="toggle_road",disabled=run.now==run.end,width="stretch"):
            run.roads(edge)
            st.rerun()
        st.caption("Manual changes apply until the next change on that road. Trucks finish the edge they are on before checking the next one.")
    
        with st.expander("Report a vehicle delay"):
            moving = [v for v,s in run.vehicles.items() if s["status"] in ("Driving","Rendezvous","Returning","Relief")]
            if moving and not finished:
                a,b,c = st.columns(3,vertical_alignment="bottom")
                who = a.selectbox("Moving truck",moving,key="delay_vehicle")
                duration = b.selectbox("Delay (minutes)",[15,30,60,120,180])
                if c.button("Apply delay",key="delay_truck"):
                    run.delay_truck(who,duration)
                    st.rerun()
            else:
                st.caption("No truck is currently moving.")
        if run.meetings:
            st.subheader("Optimized rendezvous")
            st.caption(f"Fleet handling capacity · {run.handling_rate} packages per simulated minute. Times are in minutes. Expected finish is an earliest estimate and can move as meetings compete.")
            for record in run.meetings:
                if record["id"] in run.pending:
                    done,total=record["transferred"],record["packages"]
                    st.progress(done/max(1,total),text=f"#{record['id']} · {record['node']} · {done} / {total} handoffs · {record['status']}")
            if run.coordination:
                with st.expander("Shared capacity and batch history"):
                    history=pd.DataFrame(run.coordination)
                    st.caption("Handled counts shared work slots. Transferred counts whole packages that changed trucks. Staged work waits for a payload-safe swap.")
                    st.dataframe(history.iloc[::-1],hide_index=True,height=220,alt="Shared work slots and completed handoffs by meeting and minute")
                    st.download_button("Export coordination",history.to_csv(index=False),"coordination.csv",on_click="ignore")
            st.dataframe(pd.DataFrame(run.meetings),hide_index=True,alt="Pairings, selected junctions and transfer completion times")
            st.download_button("Export meetings",pd.DataFrame(run.meetings).to_csv(index=False),"meetings.csv",on_click="ignore")
        if run.pending and run.now<run.end:
            st.caption(f"Blocked meetings may wait up to {run.patience} minutes. Cancelling stops future batches. Trucks keep the cargo they currently hold.")
            a,b,c = st.columns(3)
            mid = a.selectbox("Meeting ID",list(run.pending))
            location = b.selectbox("Meeting site",["Best available",*run.graph.nodes])
            wait = c.selectbox("Earliest start from now (min)",[0,15,30,60,90])
            a,b = st.columns(2)
            if a.button("Reschedule meeting",key="reschedule_meeting",
                        disabled=run.pending[mid]["record"]["status"]=="Transferring"):
                if run.reschedule_meeting(mid,None if location=="Best available" else location,wait):
                    st.rerun()
                else:
                    st.warning("No feasible schedule at this site and time. The existing plan is unchanged.")
            if b.button("Cancel meeting",key="cancel_meeting"):
                run.cancel_meeting(mid)
                st.rerun()
            edit_meeting(run,mid)
        if run.update_history:
            with st.expander("Membership and allocation history",expanded=True):
                history = pd.DataFrame(run.update_history)
                st.dataframe(history.iloc[::-1],hide_index=True,alt="Meeting revisions, requested truck assignments and solver outcomes")
                st.download_button("Export revisions",history.to_csv(index=False),"membership.csv",on_click="ignore")
        with st.expander("Reassign remaining deliveries",expanded=bool(run.handoffs)):
            st.caption("Both trucks meet at the next junction or waiting location. Transfers take at least 10 minutes. Each truck then delivers its own cargo.")
            for v,(other,_) in run.handoffs.items():
                exchange = run.changes.get(v,{})
                if "plans" in exchange:
                    st.write(f"{v} ↔ {other} · Meeting at {exchange['meet']}")
                    for source,dest,town,quantities in exchange["transfers"]:
                        detail = ", ".join(f"{q} {r}" for r,q in quantities.items() if q)
                        st.caption(f"{source} → {dest} · {detail} for {town}")
                else:
                    st.write(f"{v} → {other} · Handoff in progress")
            possible = {v:options for v in run.vehicles if (options:=run.replacements(v))}
            if possible:
                src,dst,button = st.columns([1,1,1],vertical_alignment="bottom")
                truck = src.selectbox("Loaded truck",list(possible),key="source_truck")
                replacement = dst.selectbox("Idle replacement",list(possible[truck]),key="relief_truck")
                partial = st.checkbox("Transfer selected packages",key="partial_mode")
                share = None
                if partial:
                    share = {}
                    cargo = run.snapshot()[0][truck]["stops"]
                    town = st.selectbox("Destination to split",list(cargo))
                    amounts = {}
                    for col,(item,qty) in zip(st.columns(3),cargo[town].items()):
                        if qty:
                            amounts[item] = col.number_input(f"{item} of {qty}",0,qty,0,key=f"move_{truck}_{town}_{item}_{qty}")
                    share[town] = amounts
                    st.caption("Enter whole units for this destination. The original truck retains all other packages.")
                if button.button("Send relief",key="send_relief",width="stretch"):
                    if run.reassign(truck,replacement,share):
                        st.rerun()
                    else:
                        st.warning("Select a positive quantity and check that both routes have enough open road capacity.")
            elif not run.handoffs:
                st.caption("A moving or waiting loaded truck and a reachable idle truck are required.")
        with st.expander("Fleet decisions and cargo transfers"):
            st.caption("The optimizer compares priority-weighted delivery times, late deliveries and vehicle return times. Automatic exchanges split orders by item and destination. The ledger records completed transfers in each direction.")
            if run.reviews:
                st.dataframe(pd.DataFrame(run.reviews[::-1]),hide_index=True,alt="Fleet optimization outcomes and number of changed assignments")
            if run.transfers:
                transfers = pd.DataFrame(run.transfers)
                st.dataframe(transfers,hide_index=True,alt="Completed transfers by town, donor, receiver and package type")
                st.download_button("Export transfers",transfers.to_csv(index=False),"transfers.csv",on_click="ignore")
            else:
                st.caption("No transfers completed yet.")
        panel(run)
    tick()
