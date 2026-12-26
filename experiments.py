from collections import Counter
from time import perf_counter

import pandas as pd
from scipy.stats import t

from engine import generate, routes, allocate, ITEMS
from simulation import simulate

STATIC = ("Greedy", "LP", "Fair LP")
FLEET = ("Fleet greedy", "MILP", "Fair MILP")
FACTORS = {"Stock %": (3, 20, 150), "Initial closure %": (4, 15, 100),
           "Road kg": (5, 500, 5000)}


def scores(demand, served, cost):
    towns = sorted({n for n,_ in demand})
    rates = [sum(served[n,r] for r in ITEMS)/sum(demand[n,r] for r in ITEMS) for n in towns]
    total = sum(rates)
    inequality = sum(abs(a-b) for a in rates for b in rates)
    return dict(coverage=100*served.total()/demand.total(), worst=100*min(rates),
                gini=inequality/(2*len(rates)*total) if total else 0.,
                unmet=demand.total()-served.total(), cost=cost, demand=demand.total())


def trial(graph, seed, method, hours, trucks, payload):
    start = perf_counter()
    missed = limited = 0
    if method in STATIC:
        plan = allocate(graph, routes(graph), method)
        served = Counter()
        for p in plan:
            served[p["destination"],p["resource"]] += p["units"]
        demand = Counter({(n,r):q for n,d in graph.nodes(data=True)
                          for r,q in d.get("demand",{}).items()})
        cost = sum(p["cost"] for p in plan)
    else:
        report = {}
        decisions = simulate(graph,seed,hours,trucks,payload,policy=method,
                             budget=500,report=report)[3]
        missed = sum(d["status"] == "No solution returned" for d in decisions)
        limited = sum(d["status"] == "Feasible" for d in decisions)
        demand, served, cost = report["demand"], report["served"], report["cost"]
    elapsed = perf_counter()-start
    penalty = sum((q-served[n,r])*ITEMS[r][1]*graph.nodes[n]["priority"]
                  for (n,r),q in demand.items())
    return dict(method=method, seconds=elapsed, limited=limited, missed=missed,
                objective=cost+penalty, **scores(demand, served, cost))


def levels(settings, factor):
    i,step,maximum = FACTORS[factor]
    x = settings[i]
    return sorted({x, max(0,x-step), min(maximum,x+step)})


def experiment(settings, count, factor, fleet=False, hours=12, trucks=1, payload=600, progress=None):
    values = levels(settings,factor)
    methods = FLEET if fleet else STATIC
    rows = []
    for seed in range(settings[0], settings[0]+count):
        for value in values:
            args = list(settings)
            args[0] = seed
            args[FACTORS[factor][0]] = value
            graph = generate(*args)
            for method in methods:
                rows.append(dict(seed=seed, level=value, **trial(graph,seed,method,hours,trucks,payload)))
                if progress:
                    progress(len(rows)/(count*len(values)*len(methods)))
    return pd.DataFrame(rows)


def summarize(frame, baseline, threshold):
    rows = []
    for (level,method), group in frame.groupby(["level","method"]):
        coverage = group.coverage
        half = t.ppf(.975,len(group)-1)*coverage.sem()
        paired = frame[frame.method == method].pivot(index="seed",columns="level",values="coverage")
        rows.append(dict(level=level,method=method,coverage=coverage.mean(),
                         low=coverage.mean()-half,high=coverage.mean()+half,
                         change=(paired[level]-paired[baseline]).mean(),
                         risk=100*(coverage<threshold).mean(),worst=group.worst.mean(),
                         gini=group.gini.mean(),cost=group.cost.mean(),unmet=group.unmet.mean(),
                         objective=group.objective.mean(),seconds=group.seconds.mean(),
                         limited=group.limited.sum(),missed=group.missed.sum()))
    return pd.DataFrame(rows)
