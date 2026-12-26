"""Route-based stochastic integer model. One decision block per observed history."""
from collections import Counter, defaultdict
from random import Random

import networkx as nx
from ortools.linear_solver import pywraplp

from engine import ITEMS
from simulation import PERIOD, simulate
from stochastic_fleet import inventory, requests


def tree(graph, seed, periods, growth, closure):
    if not 2 <= periods <= 4:
        raise ValueError("Choose two through four periods")
    states = {"R":graph}
    base = requests(graph)
    for depth in range(1,periods):
        for parent in list(states):
            if len(parent) != depth:
                continue
            for bit in "01":
                key = parent+bit
                rng = Random(f"{seed}/phase6/{key}")
                g = states[parent].copy()
                for _,_,edge in g.edges(data=True):
                    if rng.random() < (.5 if edge["closed"] else closure/100):
                        edge["closed"] = not edge["closed"]
                for t,d in g.nodes(data=True):
                    if "demand" in d:
                        d["demand"] = {r:q+round(base[t,r]*rng.uniform(0,growth/100))
                                       for r,q in d["demand"].items()}
                states[key] = g
    return states


def tours(g, hubs, towns, stops, breadth):
    open_g = nx.subgraph_view(g,filter_edge=lambda a,b: not g[a][b]["closed"])
    paths = dict(nx.all_pairs_dijkstra(open_g,weight="minutes"))

    def extend(hub,visited,legs,elapsed):
        current = visited[-1] if visited else hub
        times,ways = paths[current]
        options = sorted((times[t],t) for t in towns if t in times and t not in visited)
        if visited and breadth:
            options = options[:breadth]
        for duration,t in options:
            finish = elapsed+duration+15
            if finish+paths[t][0][hub] > PERIOD:
                continue
            new = legs+[ways[t]]
            yield hub,new+[paths[t][1][hub]]
            if len(new)<stops:
                yield from extend(hub,visited+[t],new,finish)
    for h in hubs:
        yield from extend(h,[],[],0)


def build(states,fleet,payload,stops,breadth,refill,backend,*,available=None,restocks=None):
    lp = pywraplp.Solver.CreateSolver(backend)
    if backend=="SAT":
        lp.SetNumThreads(4)
    base = inventory(states["R"])
    hubs = sorted({h for h,r in base})
    limits = {h:fleet for h in hubs} if available is None else available
    towns = sorted({t for t,r in requests(states["R"])})
    depth = max(map(len,states))
    options, remaining, served = {},{},{}
    costs, floors = [],[]
    for key,g in states.items():
        parent = key[:-1]
        probability = 2**(1-len(key))
        demand = requests(g)
        options[key] = []
        departures, roads = defaultdict(list),defaultdict(list)
        outbound,inbound = defaultdict(list),defaultdict(list)
        for hub,legs in tours(g,hubs,towns,stops,breadth):
            # Identical trucks can share an itinerary, but each must fit its own payload.
            prev = None
            for _ in range(limits[hub]):
                active = lp.BoolVar("")
                if prev is not None:
                    lp.Add(active <= prev)
                prev = active
                departures[hub].append(active)
                packages = []
                for leg in legs[:-1]:
                    t = leg[-1]
                    cargo = {}
                    for r,(kg,_) in ITEMS.items():
                        q = lp.IntVar(0,min(demand[t,r],payload//kg),"")
                        outbound[hub,r].append(q)
                        inbound[t,r].append(q)
                        cargo[r] = q
                    lp.Add(lp.Sum(list(cargo.values())) >= active)
                    packages.append(cargo)
                for j,leg in enumerate(legs):
                    load = lp.Sum([ITEMS[r][0]*q for c in packages[j:] for r,q in c.items()])
                    if j == 0:
                        lp.Add(load <= payload*active)
                    km = 0
                    for a,b in nx.utils.pairwise(leg):
                        km += g[a][b]["km"]
                        if j<len(packages):
                            roads[tuple(sorted((a,b)))].append(load)
                    costs.append(probability*.02*km*(active+load))
                options[key].append((hub,legs,active,packages))
        for h in hubs:
            lp.Add(lp.Sum(departures[h]) <= limits[h])
        for e,loads in roads.items():
            lp.Add(lp.Sum(loads) <= g.edges[e]["capacity"])
        remaining[key],served[key] = {},{}
        for k,initial in base.items():
            start = remaining[parent][k] if parent else initial
            added = round(initial*refill/100) if len(key)==3 else 0
            if restocks is not None:
                added = restocks.get(len(key)-1,{}).get(k,0)
            end = remaining[key][k] = lp.IntVar(0,initial*2 if restocks is None else initial+sum(row.get(k,0) for row in restocks.values()),"")
            lp.Add(end == start+added-lp.Sum(outbound[k]))
        final = len(key)==depth
        if final:
            floor = lp.IntVar(0,10000,"") if backend=="SAT" else lp.NumVar(0,10000,"")
            floors.append(floor)
        for t in towns:
            for r,(_,penalty) in ITEMS.items():
                k = t,r
                total = served[key][k] = lp.IntVar(0,demand[k],"")
                prior = served[parent][k] if parent else 0
                lp.Add(total == prior+lp.Sum(inbound[k]))
                costs.append(probability*(1 if final else .2)*penalty*g.nodes[t]["priority"]*(demand[k]-total))
            if final:
                lp.Add(lp.Sum([served[key][t,r] for r in ITEMS])*10000 >= floor*sum(demand[t,r] for r in ITEMS))
    return lp,options,lp.Sum(costs),lp.Sum(floors)


def frontier(states,fleet=1,payload=600,stops=2,breadth=1,refill=25,points=4,seconds=3,progress=None,backend="SAT"):
    lp,options,loss,equity = build(states,fleet,payload,stops,breadth,refill,backend)
    lp.SetTimeLimit(int(seconds*1000))
    records,attempts = [],[]
    scale = 10000*2**(max(map(len,states))-1)
    lower = lp.Add(equity >= 0)
    variables = lp.variables()

    def run(target, maximize=False, hint=None):
        lower.SetLb(max(0,int(target*scale)-scale//10000) if backend=="SAT" else target*scale)
        if hint is not None:
            lp.SetHint(variables,hint)
        if maximize:
            lp.Maximize(equity)
        else:
            lp.Minimize(loss)
        code = lp.Solve()
        ok = code in (lp.OPTIMAL,lp.FEASIBLE)
        status = "Optimal" if code==lp.OPTIMAL else "Feasible" if ok else "No incumbent"
        attempts.append(dict(goal="Equity" if maximize else "Loss",minimum_pct=100*lower.lb()/scale,
                             status=status,bound=lp.Objective().BestBound()*(100/scale if maximize else 1) if ok else None))
        if progress:
            progress(len(attempts)/(points+1))
        if not ok:
            return None
        plan = {}
        for key,choices in options.items():
            used = Counter()
            plan[key] = []
            for hub,legs,active,cargo in choices:
                if active.solution_value()<.5:
                    continue
                used[hub] += 1
                packs = [{r:round(x.solution_value()) for r,x in c.items()} for c in cargo]
                plan[key].append((f"{hub}-{used[hub]}",legs,packs))
        depth = max(map(len,states))
        rates = []
        for leaf,g in states.items():
            if len(leaf)!=depth:
                continue
            delivered = Counter()
            for j in range(1,depth+1):
                for _,legs,packs in plan[leaf[:j]]:
                    for leg,cargo in zip(legs,packs):
                        delivered[leg[-1]] += sum(cargo.values())
            rates.append(min(delivered[t]/sum(d["demand"].values()) for t,d in g.nodes(data=True) if "demand" in d))
        point = dict(loss=loss.solution_value(),worst=100*sum(rates)/len(rates),plan=plan,
                     status=status,goal=attempts[-1]["goal"])
        records.append(point)
        return point,[v.solution_value() for v in variables]

    first = run(0)
    high = run(0,True,first[1] if first else None)
    if high:
        low = first[0]["worst"]/100 if first else 0
        top = high[0]["worst"]/100
        if top-low>1e-7:
            for i in range(points-1,0,-1):
                run(max(0,low+(top-low)*i/(points-1)-1e-8),hint=high[1])
    # Compare actual attained service, including time-limited incumbents.
    result = []
    for point in sorted(records,key=lambda p:(round(p["loss"],6),-p["worst"])):
        if not result or point["worst"]>result[-1]["worst"]+1e-6:
            result.append(point)
    return result,attempts


def replay(states,point,fleet,payload,refill):
    """Validate every branch using the same SimPy ledger as single-stop dispatch."""
    manifest,events,outcomes = [],[],[]
    periods = max(map(len,states))
    for key,trips in point["plan"].items():
        for truck,legs,packs in trips:
            for i,leg in enumerate(legs):
                cargo = packs[i] if i<len(packs) else dict.fromkeys(ITEMS,0)
                manifest.append(dict(node=key,hour=(len(key)-1)*6,truck=truck,leg=i+1,
                    path=" → ".join(leg),destination=leg[-1],
                    load_kg=sum(ITEMS[r][0]*q for c in packs[i:] for r,q in c.items()),**cargo))
    for leaf in states:
        if len(leaf)!=periods:
            continue
        chain = [leaf[:j] for j in range(1,periods+1)]
        stages = [(states[k],point["plan"][k]) for k in chain]
        report = {}
        history,logs,_,_ = simulate(states["R"],0,6*periods,fleet,payload,refill=refill,
                                    tour_replay=stages,report=report)
        events.extend(dict(branch=leaf,**e) for e in logs)
        end = history[-1]
        rates = [sum(report["served"][t,r] for r in ITEMS)/sum(d["demand"].values())
                 for t,d in states[leaf].nodes(data=True) if "demand" in d]
        outcomes.append(dict(branch=leaf,coverage=100*end["delivered"]/end["demand"],
            worst=100*min(rates),transport=report["cost"],**end))
    return manifest,events,outcomes
