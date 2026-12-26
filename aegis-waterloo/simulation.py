from collections import Counter
from random import Random
from statistics import mean

import networkx as nx
import simpy
from ortools.linear_solver import pywraplp

from engine import ITEMS, routes

PERIOD = 360


def dispatch(graph, idle, stock, pending, forecast, payload, remaining, policy="MILP", demand=None, budget=1500):
    """Choose whole packages and at most one destination per idle truck."""
    solver = pywraplp.Solver.CreateSolver("SCIP")
    solver.SetTimeLimit(budget)
    paths = routes(graph)
    if policy == "Fleet greedy":
        return greedy_trips(graph, paths, idle, stock.copy(), pending.copy(), payload, remaining), "Heuristic"
    if policy not in ("MILP", "Fair MILP"):
        raise ValueError(policy)
    choices, terms, objective = [], {}, []

    def limit(key, expr, bound):
        if key not in terms:
            terms[key] = ([], bound)
        terms[key][0].append(expr)

    for truck, hub in idle.items():
        for (source, town), (minutes, km, edges, path) in paths.items():
            if hub != source or minutes + 15 > remaining:
                continue
            available = {r: min(stock[hub,r], pending[town,r], payload // kg)
                         for r,(kg,_) in ITEMS.items()}
            if not any(available.values()):
                continue
            active = solver.BoolVar("")
            limit(truck, active, 1)
            objective.append(-.04 * km * active)
            packages = {}
            for r, maximum in available.items():
                if maximum <= 0:
                    continue
                x = packages[r] = solver.IntVar(0, maximum, "")
                limit((hub,r), x, stock[hub,r])
                limit((town,r), x, pending[town,r])
                kg, penalty = ITEMS[r]
                urgency = 1 + .25 * forecast[town,r] / (pending[town,r] + forecast[town,r])
                objective.append((penalty * graph.nodes[town]["priority"] * urgency - .02*km*kg)*x)
            weight = sum(ITEMS[r][0]*x for r,x in packages.items())
            solver.Add(weight <= payload * active)
            solver.Add(weight >= active)
            for edge in edges:
                limit(edge, weight, graph.edges[edge]["capacity"])
            choices.append((truck, town, path, packages, active))
    if not choices:
        return [], "No eligible trips"
    for expressions, bound in terms.values():
        solver.Add(sum(expressions) <= bound)
    if policy == "Fair MILP":
        if demand is None:
            raise ValueError("Fair MILP requires cumulative demand")
        for town in sorted({t for _,t in paths}):
            total = sum(demand[town,r] for r in ITEMS)
            assigned = total - sum(pending[town,r] for r in ITEMS)
            new = sum(x for _,t,_,xs,_ in choices if t == town for x in xs.values())
            for target in (.25, .50, .75):
                gap = target*total - assigned
                if gap > 0:
                    gain = solver.NumVar(0, gap, "")
                    solver.Add(gain <= new)
                    objective.append(100000 * gain / total)
    solver.Maximize(sum(objective))
    status = solver.Solve()
    if status not in (solver.OPTIMAL, solver.FEASIBLE):
        return [], "No solution returned"
    return [(v,t,p,{r: round(x.solution_value()) for r,x in xs.items()})
            for v,t,p,xs,y in choices if y.solution_value() > .5], (
                "Optimal" if status == solver.OPTIMAL else "Feasible")


def greedy_trips(graph, paths, idle, stock, pending, payload, remaining):
    residual = {tuple(sorted(e)):graph.edges[e]["capacity"] for e in graph.edges}
    trips = []
    for truck,hub in sorted(idle.items()):
        candidates = []
        for (h,t),(minutes,_,edges,path) in paths.items():
            if h != hub or minutes+15 > remaining:
                continue
            space = min(payload, *(residual[e] for e in edges))
            cargo = {}
            for r in sorted(ITEMS,key=lambda r: ITEMS[r][1]/ITEMS[r][0],reverse=True):
                kg,_ = ITEMS[r]
                q = min(stock[h,r],pending[t,r],space//kg)
                if q:
                    cargo[r] = q
                    space -= q*kg
            if cargo:
                score = sum(ITEMS[r][1]*q for r,q in cargo.items())
                candidates.append((score*graph.nodes[t]["priority"]/(1+minutes),t,path,edges,cargo))
        if candidates:
            _,town,path,edges,cargo = max(candidates)
            for r,q in cargo.items():
                stock[hub,r] -= q
                pending[town,r] -= q
                for edge in edges:
                    residual[edge] -= ITEMS[r][0]*q
            trips.append((truck,town,path,cargo))
    return trips


def detour(graph, path, weight, free):
    """Replace only the unused part of this truck's round reservation."""
    credit = Counter(tuple(sorted(e)) for e in nx.utils.pairwise(path))

    def usable(u,v):
        edge = tuple(sorted((u,v)))
        return not graph[u][v]["closed"] and free[edge]+credit[edge]*weight >= weight

    try:
        new = nx.shortest_path(nx.subgraph_view(graph,filter_edge=usable),
                               path[0],path[-1],weight="minutes")
    except nx.NetworkXNoPath:
        return None
    for edge,n in credit.items():
        free[edge] += weight*n
    for e in nx.utils.pairwise(new):
        free[tuple(sorted(e))] -= weight
    return new


def simulate(original, seed, hours=72, fleet=2, payload=600, disruption=10,
             refill=25, model="Moving average", policy="MILP", budget=1500, report=None,
             reroute=True, hourly=False, replay=None, samples=3, equity=0, tour_replay=None):
    cost = 0.0
    if replay is not None and (hours != 12 or hourly):
        raise ValueError("Replay requires two six-hour rounds with boundary road changes.")
    if tour_replay is not None:
        if hourly or replay is not None or hours != 6*len(tour_replay):
            raise ValueError("Tour replay requires one road state per six-hour period")
    graph = original.copy()
    env = simpy.Environment()
    weather, demand_rng = Random(seed+10001), Random(seed+20002)
    stock = Counter({(n,r):q for n,d in graph.nodes(data=True) for r,q in d.get("stock",{}).items()})
    initial = stock.copy()
    base = {(n,r):q for n,d in graph.nodes(data=True) for r,q in d.get("demand",{}).items()}
    demand = Counter(base)
    delivered, transit = Counter(), Counter()
    homes = {f"{n}-{i+1}":n for n,d in graph.nodes(data=True) if "stock" in d for i in range(fleet)}
    idle = homes.copy()
    events, snapshots, forecasts, decisions = [], [], [], []

    def log(event, vehicle="", location="", units=0, kg=0):
        events.append(dict(minute=env.now, event=event, vehicle=vehicle,
                           location=location, units=units, kg=kg))

    road_update = env.event()

    def change_roads():
        nonlocal road_update
        for a,b,d in graph.edges(data=True):
            changed = (replay[0][a][b]["closed"] != d["closed"] if replay is not None else
                       weather.random() < (.5 if d["closed"] else disruption/100))
            if changed:
                d["closed"] = not d["closed"]
                log("Closed" if d["closed"] else "Reopened", location=f"{a} – {b}")
        road_update.succeed()
        road_update = env.event()

    def distance(path):
        return sum(graph.edges[e]["km"] for e in nx.utils.pairwise(path))

    def travel(truck,path,weight,free):
        nonlocal cost
        while len(path)>1:
            a,b = path[:2]
            if graph[a][b]["closed"]:
                new = detour(graph,path,weight,free) if reroute else None
                if new:
                    cost += .02*(1+weight)*(distance(new)-distance(path))
                    path = new
                    log("Rerouted",truck," → ".join(path),kg=weight)
                    continue
                log("Waiting for road",truck,f"{a} → {b}")
                yield road_update
                continue
            yield env.timeout(graph[a][b]["minutes"])
            path = path[1:]

    def trip(truck,town,path,cargo,free):
        weight = sum(ITEMS[r][0]*q for r,q in cargo.items())
        yield from travel(truck,path,weight,free)
        yield env.timeout(15)
        for r,q in cargo.items():
            transit[town,r] -= q
            delivered[town,r] += q
        log("Delivered",truck,town,sum(cargo.values()))
        yield from travel(truck,list(reversed(path)),0,free)
        idle[truck] = homes[truck]
        log("Returned",truck,homes[truck])

    def tour(truck,legs,packs,free):
        kg = sum(ITEMS[r][0]*q for c in packs for r,q in c.items())
        for leg,cargo in zip(legs,packs):
            yield from travel(truck,leg,kg,free)
            yield env.timeout(15)
            town = leg[-1]
            for r,q in cargo.items():
                transit[town,r] -= q
                delivered[town,r] += q
                kg -= ITEMS[r][0]*q
            log("Delivered",truck,town,sum(cargo.values()),kg)
        yield from travel(truck,legs[-1],0,free)
        idle[truck] = homes[truck]
        log("Returned",truck,homes[truck])

    def observe(k):
        return round(base[k] * demand_rng.uniform(.06,.18))

    history = {k:[observe(k) for _ in range(4)] for k in base}
    end = hours*60
    for now in range(0,end,PERIOD):
        if now:
            if tour_replay is None:
                change_roads()
            else:
                for a,b,d in graph.edges(data=True):
                    closed = tour_replay[now//PERIOD][0][a][b]["closed"]
                    if d["closed"] != closed:
                        d["closed"] = closed
                        log("Closed" if closed else "Reopened",location=f"{a} – {b}")
            if now % 720 == 0:
                for (hub,r),q in initial.items():
                    added = round(q*refill/100)
                    stock[hub,r] += added
                    if added:
                        log("Replenished", location=f"{hub} · {r}", units=added)
        forecast = {k: round(mean(h[-3:])) if model == "Moving average" else h[-1]
                    for k,h in history.items()}
        pending = demand - delivered - transit
        info = {}
        tours = []
        if tour_replay is not None:
            tours = tour_replay[now//PERIOD][1]
            trips,status = [],"Tour replay"
        elif replay is not None:
            trips, status = replay[1][now//PERIOD], "Replay"
        elif policy == "Stochastic MILP":
            from stochastic_fleet import solve, sample
            branches = []
            additions = Counter()
            if now+PERIOD < end:
                branches = list(sample(graph,seed+now,forecast,disruption,samples,6 if hourly else 1))
                if (now+PERIOD)%720 == 0:
                    additions = Counter({k:round(q*refill/100) for k,q in initial.items()})
            solution = solve(graph,branches,idle,stock,pending,payload,PERIOD,budget,
                             equity,additions,delivered+transit)
            trips,status = solution["trips"][0],solution["status"]
            info = dict(futures=len(branches),loss=solution["loss"],bound=solution["bound"])
        else:
            trips, status = dispatch(graph, idle, stock, pending, forecast, payload, end-now, policy, demand, budget)
        decisions.append(dict(hour=now//60, status=status, trips=len(trips)+len(tours),**info))
        free = {tuple(sorted(e)):graph.edges[e]["capacity"] for e in graph.edges}
        for v,legs,packs in tours:
            if v not in idle or len(legs)!=len(packs)+1 or not packs:
                raise ValueError("Invalid tour assignment")
            hub = idle.pop(v)
            position = hub
            duration = 15*len(packs)
            kg = sum(ITEMS[r][0]*q for c in packs for r,q in c.items())
            if not 0 < kg <= payload:
                raise ValueError("Invalid tour payload")
            log("Dispatched",v," → ".join([hub]+[leg[-1] for leg in legs]),
                sum(sum(c.values()) for c in packs),kg)
            for j,leg in enumerate(legs):
                if leg[0]!=position:
                    raise ValueError("Disconnected tour legs")
                position = leg[-1]
                for e in nx.utils.pairwise(leg):
                    edge = tuple(sorted(e))
                    free[edge] -= kg
                    if free[edge]<0 or graph.edges[e]["closed"]:
                        raise ValueError("Tour violates road constraints")
                    duration += graph.edges[e]["minutes"]
                cost += distance(leg)*.02*(1+kg)
                if j<len(packs):
                    if sum(packs[j].values())<=0:
                        raise ValueError("Empty delivery stop")
                    for r,q in packs[j].items():
                        if not isinstance(q,int) or not 0<=q<=min(stock[hub,r],pending[position,r]):
                            raise ValueError("Invalid tour quantity")
                        stock[hub,r] -= q
                        pending[position,r] -= q
                        transit[position,r] += q
                        kg -= ITEMS[r][0]*q
            if position!=hub or duration>PERIOD:
                raise ValueError("Tour must return home within the period")
            env.process(tour(v,legs,packs,free))
        for v,t,path,cargo in trips:
            if v not in idle or path[0]!=idle[v] or path[-1]!=t:
                raise ValueError("Unavailable vehicle or invalid dispatch route")
            hub = idle.pop(v)
            weight = sum(ITEMS[r][0]*q for r,q in cargo.items())
            if not 0 < weight <= payload:
                raise ValueError("Invalid payload")
            for e in nx.utils.pairwise(path):
                free[tuple(sorted(e))] -= weight
                if graph.edges[e]["closed"] or free[tuple(sorted(e))] < 0:
                    raise ValueError("Invalid road reservation")
            cost += distance(path)*(.04+.02*weight)
            for r,q in cargo.items():
                if not isinstance(q,int) or not 0 <= q <= min(stock[hub,r],pending[t,r]):
                    raise ValueError("Invalid shipment quantity")
                pending[t,r] -= q
                stock[hub,r] -= q
                transit[t,r] += q
            log("Dispatched",v," → ".join(path),sum(cargo.values()),weight)
            env.process(trip(v,t,path,cargo,free))
        step = 60 if hourly else PERIOD
        for boundary in range(now+step,now+PERIOD+1,step):
            while env.peek() <= boundary:
                env.step()
            if env.now < boundary:
                env.run(until=boundary)
            if boundary < now+PERIOD:
                change_roads()
        for k in base:
            actual = observe(k) if replay is None else (
                replay[0].nodes[k[0]]["demand"][k[1]]-base[k] if now==0 else 0)
            if tour_replay is not None:
                index = min(now//PERIOD+1,len(tour_replay)-1)
                actual = tour_replay[index][0].nodes[k[0]]["demand"][k[1]]-demand[k]
            history[k].append(actual)
            demand[k] += actual
            forecasts.append(dict(hour=env.now//60, town=k[0], resource=k[1],
                                  predicted=forecast[k], actual=actual))
        snapshots.append(dict(hour=env.now//60, demand=demand.total(), delivered=delivered.total(),
                              in_transit=transit.total(), stock=stock.total(),
                              busy=len(homes)-len(idle), closed=sum(d["closed"] for _,_,d in graph.edges(data=True))))
    if report is not None:
        report.update(cost=cost, demand=demand, served=delivered)
    return snapshots, events, forecasts, decisions
