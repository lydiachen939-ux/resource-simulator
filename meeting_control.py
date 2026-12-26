"""Atomic meeting changes. The SimPy thread owns all reservation writes."""
from collections import Counter
import networkx as nx
import exchange
from routing import shortest,charge
from rendezvous import kg,edge_load


def release(plan):
    budgets = {id(f):f.copy() for f in plan["free"].values()}
    for v,(_,legs,packs) in plan["plans"].items():
        bal = budgets[id(plan["free"][v])]
        charge(bal,plan["remaining"][v],-plan["weights"][v])
        for e,q in edge_load(legs,packs).items():
            bal[e] += q
    return budgets


def apply(plan,balances):
    for free in plan["free"].values():
        free.update(balances[id(free)])


def route(graph,node,destinations,packs,home,free):
    """Reserve a complete itinerary in a trial ledger, or reject the trial."""
    legs = []
    weight = sum(map(kg,packs))
    for t,cargo in zip(destinations,packs):
        leg = shortest(graph,node,t,free,weight)
        if not leg:
            return None
        charge(free,leg,weight)
        legs.append(leg)
        node = t
        weight -= kg(cargo)
    back = shortest(graph,node,home)
    return legs+[back] if back else None


def duration(g,path):
    return sum(g.edges[e]["minutes"] for e in nx.utils.pairwise(path))


def replacement(run,p,site,delay):
    budgets = release(p)
    updated,eta = {},[]
    cost = 0
    for v,(_,legs,packs) in p["plans"].items():
        bal = budgets[id(p["free"][v])]
        start = p["remaining"][v][0]
        approach = shortest(run.graph,start,site,bal,p["weights"][v])
        if not approach:
            return None
        charge(bal,approach,p["weights"][v])
        state = run.vehicles[v]
        travel = duration(run.graph,approach)
        eta.append(travel+max(0,state.get("arrival",0)-run.now,state.get("hold",0)-run.now))
        outgoing = route(run.graph,site,[leg[-1] for leg in legs[:-1]],packs,run.home[v],bal)
        if not outgoing:
            return None
        updated[v] = approach,outgoing,packs
        cost += travel+sum(duration(run.graph,leg) for leg in outgoing)
    finish = max(run.now+max(eta),run.now+delay)+10
    if finish>=run.end:
        return None
    return finish*len(updated)+cost,finish,site,updated,budgets


def signal(plan):
    event = plan["signal"]
    plan["signal"] = event.env.event()
    event.succeed()


def reschedule(run,number,site=None,delay=0,reason="Operator"):
    p = run.pending.get(number)
    if not p or p["record"]["status"]=="Transferring" or delay<0:
        return False
    options = [site] if site is not None else list(run.graph)
    best = None
    for node in options:
        if node not in run.graph:
            continue
        candidate = replacement(run,p,node,delay)
        if candidate and (best is None or candidate[0]<best[0]):
            best = candidate
    if not best:
        return False
    _,finish,node,updated,budgets = best
    apply(p,budgets)
    old = p["meet"]
    p.update(meet=node,plans=updated,revision=run.revision,arrived=set(),
             not_before=run.now+delay,blocked=None,
             remaining={v:legs[0] for v,legs in updated.items()})
    row = p["record"]
    row.update(node=node,expected=finish,status="Rescheduled",changes=row["changes"]+1,reason=reason)
    run.log("Meeting rescheduled",p["truck"],f"#{number} {old} → {node} at {finish} · {reason}")
    signal(p)
    run.wake()
    return True


def cancel(run,number,reason="Operator"):
    p = run.pending.pop(number,None)
    if not p:
        return False
    apply(p,release(p))
    p["cancelled"] = True
    p["record"].update(status="Cancelled",reason=reason,cancelled=run.now)
    run.handoffs.pop(p["truck"],None)
    run.log("Meeting cancelled",p["truck"],f"#{number} · {reason}")
    if reason=="Operator":
        # Respect explicit cancellation for the remainder of this load.
        run.transferred.update(p["plans"])
    else:
        run.cooldown.update({v:run.now+15 for v in p["plans"]})
    signal(p)
    run.wake()
    return True


def adapt(run,delayed=None):
    for number,p in list(run.pending.items()):
        if p["record"]["status"]=="Transferring":
            continue
        affected = any(run.graph.edges[e]["closed"] for v,(_,legs,_) in p["plans"].items()
                       for path in [p["remaining"][v],*legs] for e in nx.utils.pairwise(path))
        delay = delayed in p["plans"]
        if delay and run.vehicles[delayed]["hold"]-p["record"]["expected"]>run.patience:
            if run.autonomous and run.idle and number not in run.updates:
                options = []
                for v,h in run.idle.items():
                    path = shortest(run.graph,h,p["meet"])
                    if path and run.now+duration(run.graph,path)+10<run.end:
                        options.append((duration(run.graph,path),v))
                if options:
                    other = min(options)[1]
                    members = [other if v==delayed else v for v in p["plans"]]
                    if run.update_meeting(number,members,reason="Replace delayed truck"):
                        run.log("Replacement requested",delayed,other)
                        continue
            cancel(run,number,"Vehicle delay exceeds tolerance")
            continue
        if not affected and not delay and p["blocked"] is None:
            continue
        if reschedule(run,number,delay=max(0,p["not_before"]-run.now),reason="Truck delay" if delay else "Road disruption"):
            continue
        if (run.autonomous and len(p["plans"])>2 and number not in run.updates
                and p.get("last_split_attempt")!=run.revision):
            # A disconnected truck keeps its packages. The reachable group can
            # still meet when there are enough participants to exchange loads.
            reachable = nx.node_connected_component(
                nx.subgraph_view(run.graph,filter_edge=lambda a,b:not run.graph[a][b]["closed"]),
                p["meet"])
            remaining = [v for v,path in p["remaining"].items() if path[0] in reachable]
            if 2<=len(remaining)<len(p["plans"]):
                p["last_split_attempt"] = run.revision
                if run.update_meeting(number,remaining,reason="Approach disconnected"):
                    continue
        if p["blocked"] is None:
            p["blocked"] = run.now
            p["record"]["status"]="Blocked"
            run.log("Meeting blocked",p["truck"],f"#{number}")
        if run.now-p["blocked"]>=run.patience or run.now+10>=run.end:
            cancel(run,number,"Disruption timeout")


def recover(run,v,p,free):
    state = run.vehicles[v]
    run.changes.pop(v,None)
    original = p["original"][v]
    if not original:
        path = nx.shortest_path(run.graph,state["node"],run.home[v],weight="minutes")
        yield from run.empty_leg(v,path)
        return
    state["stops"] = list(original)+[run.home[v]]
    packs = list(original.values())
    # Reserve from the current node. If disconnected, retry at road changes.
    while True:
        trial = free.copy()
        legs = route(run.graph,state["node"],list(original),packs,run.home[v],trial)
        if legs:
            free.update(trial)
            run.log("Onboard orders resumed",v,state["node"],kg=state["kg"])
            yield from run.drive(v,legs,packs,free)
            return
        state.update(status="Awaiting route",path=[])
        yield run.road_update


def attend(run,v,p,free):
    state = run.vehicles[v]
    while True:
        if "successor" in p:
            if v not in p["successor"]["plans"]:
                yield from recover(run,v,p,free)
                return
            p = p["successor"]
            continue
        if p["cancelled"] or p["record"]["completed"] is not None:
            break
        path = p["remaining"][v]
        if path[0]!=state["node"]:
            raise RuntimeError("Meeting approach location mismatch")
        state["stops"] = [p["meet"]]
        if len(path)>1:
            if run.graph[path[0]][path[1]]["closed"]:
                state.update(status="Waiting",path=path)
                yield run.road_update
                continue
            # Once entered, an edge is consumed even if the meeting changes.
            p["remaining"][v] = path[1:]
            yield from run.move(v,path,"Rendezvous")
            continue
        state.update(status="At rendezvous",path=[])
        if v not in p["arrived"]:
            p["arrived"].add(v)
            run.log("Meeting arrival",v,state["node"],kg=state["kg"])
        if p["blocked"] is not None or len(p["arrived"])!=len(p["plans"]) or p["record"]["status"]=="Transferring":
            yield p["signal"]
            continue
        if run.now<p["not_before"]:
            yield p["signal"] | run.env.timeout(p["not_before"]-run.now)
            continue
        for truck in p["plans"]:
            if run.vehicles[truck]["node"]!=p["meet"]:
                raise RuntimeError("Trucks must be co-located before exchange")
            run.vehicles[truck]["status"]="Transferring"
        exchange.start(run,p)
        yield p["signal"]
    if p["cancelled"]:
        yield from recover(run,v,p,free)
    else:
        _,legs,packs = p["plans"][v]
        state["stops"] = [leg[-1] for leg in legs]
        yield from run.drive(v,legs,packs,free,p["revision"])


def finish(run,p):
    before,after = Counter(),Counter()
    loads = {}
    for truck,(_,legs,packs) in p["plans"].items():
        for t,c in p["original"][truck].items():
            before.update({(truck,t,r):q for r,q in c.items()})
        for leg,c in zip(legs,packs):
            after.update({(truck,leg[-1],r):q for r,q in c.items()})
        loads[truck]=sum(map(kg,packs))
    if before!=after or loads!=p["weights"] or max(loads.values())>run.payload:
        raise RuntimeError("Invalid meeting quantities")
    for truck,q in loads.items():
        run.vehicles[truck]["kg"]=q
        run.changes.pop(truck)
    if p["transfers"] or p["record"]["remaining"]:
        raise RuntimeError("Exchange still has pending packages")
    run.transferred.update(loads)
    run.handoffs.pop(p["truck"])
    run.pending.pop(p["record"]["id"])
    p["record"].update(completed=run.now,status="Completed")
    signal(p)
