"""Two-stage shipment and vehicle decisions in one SCIP model."""
from collections import Counter, defaultdict
from random import Random

from ortools.linear_solver import pywraplp

from engine import ITEMS, routes


def inventory(graph):
    return Counter({(h,r):q for h,d in graph.nodes(data=True) for r,q in d.get("stock",{}).items()})


def requests(graph):
    return Counter({(t,r):q for t,d in graph.nodes(data=True) for r,q in d.get("demand",{}).items()})


def solve(graph, branches, idle, stock, pending, payload, period=360,
          budget=3000, equity=0, replenishment=None, committed=None):
    """Branches contain a road graph and incremental demand. Empty means terminal round."""
    solver = pywraplp.Solver.CreateSolver("SCIP")
    solver.SetTimeLimit(budget)
    prior = Counter(committed or {})
    replenishment = replenishment or Counter()
    keys = [(t,r) for t,d in graph.nodes(data=True) if "demand" in d for r in ITEMS]
    costs, choices = [], []
    count = len(branches)

    def add_stage(g, index, needs, supply, previous=None):
        probability = 1/count if index else 1
        outgoing, incoming, roads = defaultdict(list), defaultdict(list), defaultdict(list)
        busy = defaultdict(list)
        trips = []
        paths = routes(g)
        for truck,hub in idle.items():
            used = []
            for (h,t),(minutes,km,edges,path) in paths.items():
                if h != hub or minutes+15 > period:
                    continue
                packages = {}
                for r,(kg,_) in ITEMS.items():
                    upper = min(needs[t,r],supply[h,r],payload//kg)
                    if upper <= 0:
                        continue
                    q = packages[r] = solver.IntVar(0,upper,"")
                    outgoing[h,r].append(q)
                    incoming[t,r].append(q)
                if not packages:
                    continue
                active = solver.BoolVar("")
                used.append(active)
                weight = solver.Sum([ITEMS[r][0]*q for r,q in packages.items()])
                solver.Add(weight <= payload*active)
                solver.Add(weight >= active)
                if 2*minutes+15 > period:
                    busy[truck].append(active)
                for edge in edges:
                    roads[edge].append(weight)
                costs.append(probability*km*(.04*active+.02*weight))
                trips.append((truck,t,path,packages,active))
            solver.Add(solver.Sum(used + (previous[2][truck] if previous else [])) <= 1)
        for edge,terms in roads.items():
            solver.Add(solver.Sum(terms) <= g.edges[edge]["capacity"])
        for k,terms in outgoing.items():
            solver.Add(solver.Sum(terms + (previous[0][k] if previous else [])) <= supply[k])
        gaps = defaultdict(list)
        for t,r in keys:
            k = (t,r)
            assigned = solver.Sum(incoming[k] + (previous[1][k] if previous else []))
            gap = needs[k]-assigned
            solver.Add(gap >= 0)
            gaps[t].append(gap)
            penalty = ITEMS[r][1]*graph.nodes[t]["priority"]
            scale = .2 if not index and count else probability
            costs.append(scale*penalty*gap)
        if equity and (index or not count):
            worst = solver.NumVar(0,1,"")
            for t,terms in gaps.items():
                total = sum(needs[t,r]+prior[t,r] for r in ITEMS)
                if total:
                    solver.Add(solver.Sum(terms) <= total*worst)
            costs.append(probability*equity*worst)
        choices.append(trips)
        return outgoing,incoming,busy

    first = add_stage(graph,0,pending,stock)
    for i,(future,extra) in enumerate(branches,1):
        add_stage(future,i,pending+extra,stock+replenishment,first)
    solver.Minimize(solver.Sum(costs))
    code = solver.Solve()
    if code not in (solver.OPTIMAL,solver.FEASIBLE):
        return dict(status="No solution returned",trips=[[] for _ in choices],loss=None,bound=None)
    trips = [[(v,t,path,{r:round(q.solution_value()) for r,q in cargo.items()})
              for v,t,path,cargo,y in stage if y.solution_value()>.5] for stage in choices]
    return dict(status="Optimal" if code == solver.OPTIMAL else "Feasible",trips=trips,
                loss=solver.Objective().Value(),bound=solver.Objective().BestBound())


def sample(graph,seed,forecast,disruption,count,updates):
    """Use forecast history only. Do not consume the simulator's weather or demand streams."""
    rng = Random(seed+810000)
    for _ in range(count):
        future = graph.copy()
        for _ in range(updates):
            for _,_,edge in future.edges(data=True):
                if rng.random() < (.5 if edge["closed"] else disruption/100):
                    edge["closed"] = not edge["closed"]
        extra = Counter({k:round(q*rng.uniform(.5,1.5)) for k,q in forecast.items()})
        yield future,extra


def evaluate(graph, scenarios, fleet, payload, budget, equity):
    """Execute the same first decision plus one conditional plan in each SimPy run."""
    from simulation import simulate
    scenarios = list(scenarios)
    demand = requests(graph)
    homes = {f"{h}-{i+1}":h for h,d in graph.nodes(data=True) if "stock" in d for i in range(fleet)}
    branches = [(g,requests(g)-demand) for g in scenarios]
    result = solve(graph,branches,homes,inventory(graph),demand,payload,budget=budget,equity=equity)
    outcomes,logs,manifest = [],[],[]
    if result["loss"] is None:
        return result
    for i,trips in enumerate(result["trips"]):
        for v,t,path,cargo in trips:
            manifest.append(dict(future=i,truck=v,town=t,route=" → ".join(path),
                                 kg=sum(ITEMS[r][0]*q for r,q in cargo.items()),
                                 **{r:cargo.get(r,0) for r in ITEMS}))
    for i,g in enumerate(scenarios,1):
        report = {}
        replay = (g,[result["trips"][0],result["trips"][i]])
        history,events,_,_ = simulate(graph,0,12,fleet,payload,report=report,replay=replay)
        last = history[-1]
        rates = [sum(report["served"][t,r] for r in ITEMS)/sum(d["demand"].values())
                 for t,d in g.nodes(data=True) if "demand" in d]
        outcomes.append(dict(future=i,demand=last["demand"],delivered=last["delivered"],
                             coverage=100*last["delivered"]/last["demand"],worst=100*min(rates),
                             stock=last["stock"],busy=last["busy"],transport=report["cost"]))
        logs.extend(dict(future=i,**e) for e in events)
    return dict(**result,outcomes=outcomes,logs=logs,manifest=manifest)

