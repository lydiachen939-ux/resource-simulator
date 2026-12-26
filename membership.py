"""Versioned membership and whole-package updates for pending meetings."""
from collections import Counter,defaultdict
from copy import deepcopy

import networkx as nx
from ortools.sat.python import cp_model

from engine import ITEMS
from meeting_control import duration,release,signal
from rendezvous import edge_load,kg,transfer_list
from routing import charge,shortest


def eligible(run,number):
    snapshots,_ = run.snapshot()
    return sorted(set(run.pending[number]["plans"]) | set(run.idle) |
                  {v for v,s in snapshots.items() if s["allow_transfer"]})


def prepare(run,number,members,pin):
    p = run.pending.get(number)
    if not p or run.now>=run.end:
        return None
    if len(set(members))!=len(members) or len(members)<2:
        return None
    snapshots,_ = run.snapshot()
    balances = release(p)
    free = dict(p["free"])
    original,starts,remaining = {},{},{}
    for v in members:
        if v in p["plans"]:
            original[v] = p["original"][v]
            starts[v] = p["remaining"][v][0]
        elif v in run.idle:
            original[v] = {}
            starts[v] = run.home[v]
            free[v] = free[p["truck"]]
        elif v in snapshots and snapshots[v]["allow_transfer"]:
            state = snapshots[v]
            starts[v] = state["meet"]
            original[v] = state["stops"]
            free[v] = run.active[v][2]
            bal = balances.setdefault(id(free[v]),free[v].copy())
            for e,q in edge_load(state["legs"],list(original[v].values())).items():
                bal[e] += q
        else:
            return None
        s = run.vehicles[v]
        remaining[v] = max(s.get("arrival",0),s.get("hold",0))
    if not any(original.values()):
        return None
    token = (run.revision,p["record"]["changes"],deepcopy(original),starts,remaining,
             {v:id(f) for v,f in free.items()},{id(f):f.copy() for f in free.values()})
    data = dict(graph=run.graph.copy(),members=tuple(members),original=deepcopy(original),
                home=run.home.copy(),site=p["meet"],payload=run.payload,limit=run.stops,
                starts=starts,arrival=remaining,now=run.now,end=run.end,earliest=p["not_before"],
                ledgers=balances,cohort={v:id(f) for v,f in free.items()},pin=pin)
    return token,free,data


def solve(graph,members,original,home,site,payload,limit,starts,arrival,now,end,
          earliest,ledgers,cohort,pin):
    """Select one feasible tour per member and conserve every town/item total."""
    total = Counter()
    approach = {}
    finish = earliest
    for v in members:
        for t,pack in original[v].items():
            total.update({(t,r):q for r,q in pack.items() if q})
        weight = sum(map(kg,original[v].values()))
        bal = ledgers[cohort[v]]
        path = shortest(graph,starts[v],site,bal,weight)
        if not path:
            return None
        approach[v] = path
        charge(bal,path,weight)
        finish = max(finish,max(now,arrival[v])+duration(graph,path))
    finish += 10
    if finish>=end or sum(total.values())<len(members):
        return None
    opened = nx.subgraph_view(graph,filter_edge=lambda a,b:not graph[a][b]["closed"])
    paths = dict(nx.all_pairs_dijkstra(opened,weight="minutes"))
    towns = sorted({t for t,r in total})
    if any(t not in paths[site][0] for t in towns+[home[v] for v in members]):
        return None
    # Include every single-town tour, nearest extensions and each original order.
    orders = set()
    for t in towns:
        order = [t]
        orders.add(tuple(order))
        while len(order)<min(limit,len(towns)):
            order.append(min((d for d in towns if d not in order),
                             key=lambda d:paths[order[-1]][0][d]))
            orders.add(tuple(order))
    model = cp_model.CpModel()
    assigned,roads,options = defaultdict(list),defaultdict(list),defaultdict(list)
    costs = []
    for v in members:
        candidates = set(orders)
        if 0<len(original[v])<=limit:
            candidates.add(tuple(original[v]))
        for order in sorted(candidates):
            active = model.new_bool_var("")
            node,elapsed = site,0
            legs,packs = [],[]
            for t in order:
                legs.append(paths[node][1][t])
                elapsed += paths[node][0][t]+15
                node = t
                cargo = {}
                for r,(weight,penalty) in ITEMS.items():
                    if total[t,r]:
                        q = cargo[r] = model.new_int_var(0,min(total[t,r],payload//weight),"")
                        assigned[v,t,r].append(q)
                        costs.append(q*(elapsed+10000*(finish+elapsed>end))*graph.nodes[t]["priority"])
                model.add(sum(cargo.values())>=active)
                packs.append(cargo)
            load = sum(kg(c) for c in packs)
            model.add(load<=payload*active)
            for leg,cargo in zip(legs,packs):
                for e in nx.utils.pairwise(leg):
                    roads[cohort[v],tuple(sorted(e))].append(load)
                load = load-kg(cargo)
            legs.append(paths[node][1][home[v]])
            costs.append(active*(elapsed+paths[node][0][home[v]]))
            options[v].append((active,legs,packs))
        model.add_exactly_one(a for a,_,_ in options[v])
    for k,q in total.items():
        model.add(sum(x for v in members for x in assigned[v,*k])==q)
    for (ledger,e),loads in roads.items():
        model.add(sum(loads)<=ledgers[ledger][e])
    if pin:
        truck,town,item,quantity = pin
        if truck not in members or type(quantity)!=int or not 0<=quantity<=total[town,item]:
            return None
        model.add(sum(assigned[truck,town,item])==quantity)
    model.minimize(sum(costs))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2
    solver.parameters.num_search_workers = 2
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE):
        return None
    plans = {}
    for v in members:
        _,legs,packs = next(o for o in options[v] if solver.value(o[0]))
        cargo = [{r:int(solver.value(c.get(r,0))) for r in ITEMS} for c in packs]
        plans[v] = (approach[v],legs,cargo)
        for e,q in edge_load(legs,cargo).items():
            ledgers[cohort[v]][e] -= q
    transfers = transfer_list(plans,original,towns)
    return plans,transfers,finish,ledgers,solver.status_name(status)


def apply_update(run,request,answer):
    number,members,pin,token,reason,minute = request
    current = prepare(run,number,members,pin)
    if not current or current[0]!=token:
        return "Stale"
    if answer is None:
        return "No feasible update returned"
    plans,transfers,_,balances,status = answer
    _,free,data = current
    p = run.pending[number]
    finish = max([p["not_before"]]+[max(run.now,data["arrival"][v])+duration(run.graph,plans[v][0]) for v in members])+10
    if finish>=run.end:
        return "Expired"
    prior = set(p["plans"])
    joined = set(members)-prior
    left = prior-set(members)
    if not joined and not left and all(p["plans"][v][1:]==plans[v][1:] for v in members):
        return "Already current"
    if any(min(b.values(),default=0)<0 for b in balances.values()):
        return "Capacity changed"
    for f in free.values():
        f.update(balances[id(f)])
    # Leave old in-flight generators attached to their original event until the
    # next junction. They follow successor links or recover their original orders.
    updated = dict(p,plans=plans,original=data["original"],free={v:free[v] for v in members},
                   weights={v:run.vehicles[v]["kg"] for v in members},
                   truck=members[0],other=members[1],remaining={v:plans[v][0] for v in members},
                   arrived=set(),blocked=None,transfers=transfers,revision=run.revision,
                   signal=run.env.event())
    p["successor"] = updated
    run.pending[number] = updated
    run.handoffs.pop(p["truck"],None)
    run.handoffs[members[0]] = ", ".join(members[1:]),updated["signal"]
    for v in members:
        run.changes[v] = updated
        if v in joined and v in run.idle:
            run.idle.pop(v)
            run.env.process(run.meet(v,updated,free[v]))
    for v in left:
        run.cooldown[v] = run.now+15
    row = p["record"]
    row.update(status="Reallocated",changes=row["changes"]+1,reason=reason,expected=finish,
               first=members[0],second=members[1],trucks=", ".join(members),
               packages=sum(sum(c.values()) for _,_,_,c in transfers),
               two_way=len({a for a,_,_,_ in transfers})>=2)
    row.update(remaining=row["packages"],packages=row["packages"]+row["transferred"])
    run.log("Cargo reallocated",members[0],f"#{number} · joined {sorted(joined)} · left {sorted(left)}")
    signal(p)
    run.wake()
    return status


def request_update(run,number,members,pin=None,reason="Operator"):
    members = tuple(members)
    if number in run.updates:
        return False
    current = prepare(run,number,members,pin)
    if not current:
        return False
    token,_,data = current
    request = (number,members,pin,token,reason,run.now)
    if run.repairs:
        run.updates[number] = (run.repairs.submit(solve,**data),request)
        return True
    return complete(run,request,solve(**data))


def complete(run,request,answer):
    number,members,pin,_,reason,minute = request
    outcome = apply_update(run,request,answer)
    run.update_history.append(dict(meeting=number,requested=minute,finished=run.now,
        members=", ".join(members),reason=reason,outcome=outcome,assignment=str(pin or "Optimize")))
    ok = outcome in ("OPTIMAL","FEASIBLE","Already current")
    if not ok and reason=="Replace delayed truck" and number in run.pending:
        p = run.pending[number]
        if p["record"]["changes"]==request[3][1] and p["record"]["status"]!="Transferring":
            run.cancel_meeting(number,"No feasible replacement")
    return ok

