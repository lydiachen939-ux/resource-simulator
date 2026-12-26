"""Shared, minute-by-minute allocation of package handling across live meetings."""
from collections import defaultdict
from copy import deepcopy

from ortools.sat.python import cp_model

from engine import ITEMS
from rendezvous import kg


def start(run,p):
    row = p["record"]
    p.update(service_minutes=0,credit=0,idle_minutes=0,
             work=sum(sum(pack.values()) for _,_,_,pack in p["transfers"]))
    row.update(status="Transferring",started=run.now,remaining=p["work"])
    if not run.coordinator_running:
        run.coordinator_running=True
        run.env.process(coordinator(run))


def coordinator(run):
    from meeting_control import finish
    try:
        while run.now<run.end:
            yield run.env.timeout(1)
            active = [p for p in run.pending.values() if p["record"]["status"]=="Transferring"]
            if not active:
                break
            ready = [p for p in active if p["record"]["id"] not in run.updates and
                     p["record"]["started"]<run.now]
            for p in ready:
                p["service_minutes"]+=1
            allocate(run,ready)
            for p in ready:
                row=p["record"]
                row["expected"]=run.now+max(10-p["service_minutes"],
                    (row["remaining"]-p["credit"]+run.handling_rate-1)//run.handling_rate)
                if not row["remaining"] and p["service_minutes"]>=10:
                    finish(run,p)
    finally:
        run.coordinator_running=False


def allocate(run,active):
    """One integer solve shares crew time. Coupled swaps may need accumulated work."""
    model=cp_model.CpModel()
    jobs=[]
    objective=[]
    for p in active:
        row=p["record"]
        outstanding=row["remaining"]
        if not outstanding:
            continue
        due=p["work"]*min(10,p["service_minutes"])//10
        limit=due-(p["work"]-outstanding)-p["credit"]
        if limit<=0 and not p["credit"]:
            continue
        effort=model.new_int_var(0,max(0,limit),"")
        moves=[]
        changes=defaultdict(list)
        urgency=0
        for i,(src,dst,t,pack) in enumerate(p["transfers"]):
            for r,n in pack.items():
                if not n:
                    continue
                priority=run.graph.nodes[t]["priority"]*ITEMS[r][1]
                urgency=max(urgency,priority)
                x=model.new_int_var(0,n,"")
                moves.append((i,r,x))
                changes[src].append(-x*ITEMS[r][0])
                changes[dst].append(x*ITEMS[r][0])
                objective.append((1000+priority)*x)
        for truck,terms in changes.items():
            model.add_linear_constraint(sum(terms),-p["weights"][truck],run.payload-p["weights"][truck])
        model.add(sum(x for _,_,x in moves)<=effort+p["credit"])
        served=model.new_bool_var("")
        model.add(effort>=served)
        model.add(effort<=run.handling_rate*served)
        # Maximize meetings served, then favor urgent goods and growing queues.
        objective.append((10000+20000*p["idle_minutes"])*served)
        objective.append((1+urgency)*effort)
        jobs.append((p,effort,moves))
    if not jobs:
        return
    model.add(sum(e for _,e,_ in jobs)<=run.handling_rate)
    model.maximize(sum(objective))
    solver=cp_model.CpSolver()
    solver.parameters.num_search_workers=1
    solver.parameters.max_time_in_seconds=.15
    code=solver.solve(model)
    ok=code in (cp_model.OPTIMAL,cp_model.FEASIBLE)
    for p,e,moves in jobs:
        work=int(solver.value(e)) if ok else 0
        quantities={(i,r):int(solver.value(x)) for i,r,x in moves if ok and solver.value(x)}
        p["credit"]+=work
        p["idle_minutes"]=0 if work else p["idle_minutes"]+1
        if quantities:
            commit(run,p,quantities)
        run.coordination.append(dict(minute=run.now,meeting=p["record"]["id"],site=p["meet"],
                competing=len(jobs),capacity=run.handling_rate,handled=work,
                transferred=sum(quantities.values()),staged=p["credit"],
                remaining=p["record"]["remaining"],status=solver.status_name(code)))


def commit(run,p,quantities):
    """Validate the entire simultaneous swap before changing any onboard load."""
    loads=deepcopy(p["original"])
    remaining=[]
    receipts=[]
    row=p["record"]
    for i,(donor,receiver,town,pack) in enumerate(p["transfers"]):
        moved={r:quantities.get((i,r),0) for r in ITEMS}
        rest={r:pack.get(r,0)-q for r,q in moved.items()}
        if any(rest.values()):
            remaining.append((donor,receiver,town,rest))
        if not any(moved.values()):
            continue
        target=loads[receiver].setdefault(town,dict.fromkeys(ITEMS,0))
        source=loads[donor][town]
        for r,q in moved.items():
            if not 0<=q<=min(source.get(r,0),pack.get(r,0)):
                raise RuntimeError("Invalid package transfer")
            source[r]=source.get(r,0)-q
            target[r]=target.get(r,0)+q
        if not any(source.values()):
            del loads[donor][town]
        receipts.append(dict(meeting=row["id"],minute=run.now,donor=donor,receiver=receiver,
                             junction=p["meet"],town=town,kg=kg(moved),**moved))
    weights={v:sum(kg(c) for c in cargo.values()) for v,cargo in loads.items()}
    if max(weights.values())>run.payload or sum(weights.values())!=sum(p["weights"].values()):
        raise RuntimeError("Transfer would violate payload or cargo conservation")
    p.update(original=loads,weights=weights,transfers=remaining)
    for v,q in weights.items():
        run.vehicles[v]["kg"]=q
    units=sum(quantities.values())
    p["credit"]-=units
    row["transferred"]+=units
    row["remaining"]-=units
    run.transfers.extend(receipts)
    run.log("Transfer batch",location=f"#{row['id']} · {p['meet']}",units=units,
            kg=sum(r["kg"] for r in receipts))
