"""Generate and jointly select route replacements at upcoming junctions."""
from collections import Counter, defaultdict
from itertools import permutations
from functools import lru_cache

import networkx as nx
from ortools.sat.python import cp_model

from engine import ITEMS
from routing import shortest
from rendezvous import candidates, add_pattern, extract, groups


def weight(pack):
    return sum(ITEMS[r][0]*q for r,q in pack.items())


def reservations(legs,packs):
    loads = Counter()
    kg = sum(map(weight,packs))
    for leg,cargo in zip(legs,packs):
        for edge in nx.utils.pairwise(leg):
            loads[tuple(sorted(edge))] += kg
        kg -= weight(cargo)
    return loads


def divide(stops,share):
    """Validate an exact integer split, preserving each item's destination."""
    if not share or not set(share)<=set(stops):
        return None
    keep,give = {},{}
    for t,c in stops.items():
        part = share.get(t,{})
        if not set(part)<=set(c) or any(type(q)!=int or not 0<=q<=c[r] for r,q in part.items()):
            return None
        moved = {r:part.get(r,0) for r in c}
        left = {r:q-moved[r] for r,q in c.items()}
        if any(moved.values()):
            give[t] = moved
        if any(left.values()):
            keep[t] = left
    return (keep,give) if give else None


def alternatives(graph,now,end,home,idle,snapshots,manual=None):
    @lru_cache(None)
    def path(a,b):
        return shortest(graph,a,b)

    def duration(leg):
        return sum(graph.edges[e]["minutes"] for e in nx.utils.pairwise(leg))

    def itinerary(start,base,stops,delay):
        legs,packs = [],[]
        at,elapsed,score = start,delay,0
        for town,cargo in stops.items():
            leg = path(at,town)
            if not leg:
                return None
            legs.append(leg)
            packs.append(cargo)
            elapsed += duration(leg)+15
            priority = graph.nodes[town]["priority"]
            score += elapsed*priority*sum(cargo.values())
            if now+elapsed>end:
                score += 10000*priority*sum(cargo.values())
            at = town
        back = path(at,base)
        if not back:
            return None
        legs.append(back)
        return legs,packs,score+elapsed+duration(back)

    for truck,s in snapshots.items():
        stops = s["stops"]
        meet = s["meet"]
        delay = max(0,s["arrival"]-now)
        baseline = itinerary(meet,home[truck],stops,delay)
        # Score the actual committed path rather than a hypothetical shortcut.
        score = 0
        elapsed = delay
        for leg,(town,cargo) in zip(s["legs"],stops.items()):
            elapsed += duration(leg)+15
            if any(graph.edges[e]["closed"] for e in nx.utils.pairwise(leg)):
                elapsed += 10000
            score += (elapsed+10000*(now+elapsed>end))*graph.nodes[town]["priority"]*sum(cargo.values())
        score += elapsed+duration(s["legs"][-1])
        if not baseline:
            score += 10000
        original = reservations(s["legs"],list(stops.values()))

        def candidate(keep,give,other):
            wait = delay
            approach = None
            if other:
                approach = path(idle[other],meet)
                if not approach:
                    return
                wait = max(delay,duration(approach))+10
                if now+wait>=end:
                    return
            donor = itinerary(meet,home[truck],keep,wait)
            receiver = itinerary(meet,home[other],give,wait) if other else None
            if not donor or (other and not receiver):
                return
            value = donor[2]+(receiver[2] if receiver else 0)
            gain = score-value
            if not manual and gain<=0:
                return
            delta = reservations(*donor[:2])
            if receiver:
                delta.update(reservations(*receiver[:2]))
            delta.subtract(original)
            yield dict(truck=truck,other=other,meet=meet,approach=approach,
                       donor=donor[:2],receiver=receiver[:2] if receiver else None,
                       gain=gain,delta=delta,cohort=s["cohort"],arrival=s["arrival"])

        if manual:
            other,share = manual
            split = divide(stops,share)
            if split and other in idle:
                yield from candidate(*split,other)
            continue
        for order in permutations(stops):
            yield from candidate({t:stops[t] for t in order},{},None)
            if not s["allow_transfer"]:
                continue
            for i in range(len(order)):
                keep = {t:stops[t] for t in order[:i]}
                give = {t:stops[t] for t in order[i:]}
                for other in idle:
                    yield from candidate(keep,give,other)


def optimize(graph,now,end,home,idle,snapshots,capacity,payload=None,stops=3,*,preset=False):
    options = list(alternatives(graph,now,end,home,idle,snapshots))
    patterns = []
    model = cp_model.CpModel()
    vehicles,roads = defaultdict(list),defaultdict(list)
    chosen = []
    for i,o in enumerate(options):
        x = model.new_bool_var(f"route_{i}")
        chosen.append(x)
        vehicles[o["truck"]].append(x)
        if o["other"]:
            vehicles[o["other"]].append(x)
        for edge,q in o["delta"].items():
            if q:
                roads[o["cohort"],edge].append(q*x)
    if payload:
        for generate in (candidates,groups):
            for c in generate(graph,now,end,home,idle,snapshots,payload,stops):
                patterns.append((c,add_pattern(model,c,vehicles,roads)))
    if not options and not patterns:
        return [],"No improvement"
    for xs in vehicles.values():
        model.add_at_most_one(xs)
    for (cohort,edge),terms in roads.items():
        model.add(sum(terms)<=capacity[cohort][edge])
    model.maximize(sum(x*o["gain"] for x,o in zip(chosen,options))+sum(v[1] for _,v in patterns))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5. if preset else max(.75, min(5.,len(snapshots)*.25))
    solver.parameters.num_search_workers = 2
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE):
        return [],"No incumbent"
    selected = [o for o,x in zip(options,chosen) if solver.value(x)]
    selected.extend(extract(c,v,solver) for c,v in patterns if solver.value(v[0]))
    return selected,solver.status_name(status)
