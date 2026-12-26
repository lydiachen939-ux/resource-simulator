"""Two-period continuous allocation with finite, equally likely recourse scenarios."""
from random import Random
from ortools.linear_solver import pywraplp
from engine import ITEMS, routes


def futures(graph, seed, count, growth, closure):
    demand_rng, roads_rng = Random(seed+31000), Random(seed+41000)
    for _ in range(count):
        future = graph.copy()
        for _,_,edge in future.edges(data=True):
            if not edge["closed"]:
                edge["closed"] = roads_rng.random() < closure/100
        for _,data in future.nodes(data=True):
            if "demand" in data:
                data["demand"] = {r:q+round(q*demand_rng.uniform(0,growth/100))
                                  for r,q in data["demand"].items()}
        yield future


def frontier(graph, scenarios, points=7):
    scenarios = list(scenarios)
    if not scenarios or points < 2:
        raise ValueError("Provide at least one future and two frontier samples.")
    lp = pywraplp.Solver.CreateSolver("GLOP")
    inf = lp.infinity()
    stock = {(h,r):q for h,d in graph.nodes(data=True) for r,q in d.get("stock",{}).items()}
    towns = [t for t,d in graph.nodes(data=True) if "demand" in d]
    shipments = []
    costs = []

    def stage(g, index):
        outgoing = {k:[] for k in stock}
        incoming = {(t,r):[] for t in towns for r in ITEMS}
        loads = {}
        for (h,t),(_,km,edges,path) in routes(g).items():
            for r,(kg,_) in ITEMS.items():
                x = lp.NumVar(0,stock[h,r],"")
                shipments.append((index,h,t,r,path,x))
                costs.append((x,.02*km*kg/(len(scenarios) if index else 1)))
                outgoing[h,r].append(x)
                incoming[t,r].append(x)
                for edge in edges:
                    loads.setdefault(edge,[]).append(kg*x)
        for edge,terms in loads.items():
            lp.Add(lp.Sum(terms) <= g.edges[edge]["capacity"])
        return outgoing,incoming

    first, now = stage(graph,0)
    def penalty(t,r):
        return graph.nodes[t]["priority"]*ITEMS[r][1]

    delay = []
    for (t,r),terms in now.items():
        gap = graph.nodes[t]["demand"][r]-lp.Sum(terms)
        lp.Add(gap >= 0)
        delay.append(.2*penalty(t,r)*gap)

    floors, losses, outcomes = [], [], []
    for i,g in enumerate(scenarios,1):
        later,extra = stage(g,i)
        for k,q in stock.items():
            lp.Add(lp.Sum(first[k]+later[k]) <= q)
        floor = lp.NumVar(0,1,"")
        floors.append(floor)
        gaps, rates = [], []
        for t in towns:
            need = g.nodes[t]["demand"]
            assigned = []
            for r,q in need.items():
                amount = lp.Sum(now[t,r]+extra[t,r])
                gap = q-amount
                lp.Add(gap >= 0)
                losses.append(penalty(t,r)*gap/len(scenarios))
                gaps.append(gap)
                assigned.append(amount)
            rate = lp.Sum(assigned)*(1/sum(need.values()))
            lp.Add(floor <= rate)
            rates.append(rate)
        outcomes.append((sum(sum(g.nodes[t]["demand"].values()) for t in towns),gaps,rates))

    equity = lp.Sum(floors)*(1/len(scenarios))
    transport = lp.Sum([x*c for x,c in costs])
    loss = transport+lp.Sum(delay+losses)
    bound = lp.Constraint(0,inf)
    for f in floors:
        bound.SetCoefficient(f,1/len(scenarios))

    def optimize(expr, maximize=False):
        (lp.Maximize if maximize else lp.Minimize)(expr)
        if lp.Solve() != lp.OPTIMAL:
            raise RuntimeError("No optimal stochastic plan found.")

    def snapshot():
        plans = [dict(future=i,warehouse=h,town=t,item=r,route=" → ".join(path),
                      units=x.solution_value()) for i,h,t,r,path,x in shipments if x.solution_value()>1e-7]
        results = []
        for i,(total,gaps,rates) in enumerate(outcomes,1):
            unmet = sum(x.solution_value() for x in gaps)
            results.append(dict(future=i,demand=total,unmet=unmet,coverage=100*(1-unmet/total),
                                worst=100*min(x.solution_value() for x in rates)))
        return dict(loss=loss.solution_value(),transport=transport.solution_value(),
                    worst=sum(r["worst"] for r in results)/len(results),
                    coverage=sum(r["coverage"] for r in results)/len(results),
                    immediate=sum(p["units"] for p in plans if not p["future"]),
                    plans=plans,outcomes=results)

    optimize(equity,True)
    highest = equity.solution_value()
    optimize(loss)
    first_plan = snapshot()
    low = first_plan["worst"]/100
    samples = [first_plan]
    if highest-low > 1e-7:
        for i in range(1,points):
            bound.SetLb(low+(highest-low)*i/(points-1)-1e-9)
            optimize(loss)
            candidate = snapshot()
            if candidate["worst"] > samples[-1]["worst"]+1e-6:
                while samples and candidate["loss"] <= samples[-1]["loss"]+1e-6:
                    samples.pop()
                samples.append(candidate)
    return samples
