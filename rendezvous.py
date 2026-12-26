"""Joint meeting-site and integer package choices for the live fleet."""
from collections import Counter
from typing import Any
from functools import lru_cache
from itertools import permutations, product

import networkx as nx
from engine import ITEMS


def kg(pack):
    return sum(ITEMS[r][0]*q for r,q in pack.items())


def edge_load(paths,packs):
    loads = Counter()
    weight = sum(map(kg,packs))
    for path,cargo in zip(paths,packs):
        for edge in nx.utils.pairwise(path):
            loads[tuple(sorted(edge))] += weight
        weight -= kg(cargo)
    return loads


def candidates(graph,now,end,home,idle,snaps,payload,stops):
    opened = nx.subgraph_view(graph,filter_edge=lambda a,b:not graph[a][b]["closed"])
    routes = dict(nx.all_pairs_dijkstra(opened,weight="minutes"))
    def time(a,b):
        return routes[a][0][b]

    def baseline(s):
        if not s["stops"]:
            return 0
        elapsed = max(0,s["arrival"]-now)
        score = 0
        for i,leg in enumerate(s["legs"]):
            for e in nx.utils.pairwise(leg):
                elapsed += graph.edges[e]["minutes"]+10000*graph.edges[e]["closed"]
            if i<len(s["stops"]):
                t = leg[-1]
                elapsed += 15
                score += graph.nodes[t]["priority"]*sum(s["stops"][t].values())*(
                    elapsed+10000*(now+elapsed>end))
        return score+elapsed

    available = {v:s for v,s in snaps.items() if s["allow_transfer"]}
    relief: dict[str,dict[str,Any]] = {v:dict(meet=h,arrival=now,stops={},legs=[],cohort=None) for v,h in idle.items()}
    for a,left in available.items():
        others = [b for b in available if b>a]+list(idle)
        if len(available)+len(idle)>9:
            distance = routes[left["meet"]][0]
            others = sorted(others,key=lambda b:distance.get((available.get(b) or relief[b])["meet"],float("inf")))[:3]
        for b in others:
            right = available.get(b) or relief[b]
            actors = (a,b)
            pair = (left,right)
            u,v = left["meet"],right["meet"]
            reachable = routes[u][0]
            towns = tuple(sorted(left["stops"].keys() | right["stops"].keys()))
            if any(t not in reachable for t in (v,*towns,home[a],home[b])):
                continue
            totals = {t:{r:sum(s["stops"].get(t,{}).get(r,0) for s in pair) for r in ITEMS} for t in towns}
            old = sum(baseline(s) for s in pair)
            waits = [max(0,s["arrival"]-now) for s in pair]

            def arrivals(node):
                return [waits[0]+time(u,node),waits[1]+time(v,node)]

            def rank(node):
                eta = arrivals(node)
                return 2*max(eta)+sum(eta)+sum(time(node,t) for t in towns)/len(towns)

            sites = list(dict.fromkeys([u,v]+sorted(reachable,key=rank)[:4]))
            for meet in sites:
                eta = arrivals(meet)
                start = max(eta)+10
                if now+start>=end:
                    continue
                inbound = [routes[src][1][meet] for src in (u,v)]
                @lru_cache(None)
                def best(i,subset):
                    def itinerary(order):
                        node,elapsed,score = meet,start,0
                        delivery = {}
                        legs = []
                        for t in order:
                            legs.append(routes[node][1][t])
                            elapsed += time(node,t)+15
                            delivery[t] = graph.nodes[t]["priority"]*(elapsed+10000*(now+elapsed>end))
                            score += delivery[t]*sum(totals[t].values())
                            node=t
                        base = home[actors[i]]
                        legs.append(routes[node][1][base])
                        return score+elapsed+time(node,base),legs,delivery,elapsed+time(node,base)
                    return min((itinerary(o) for o in permutations(subset)),key=lambda x:x[0])

                buckets = [[],[]]
                for sides in product((1,2,3),repeat=len(towns)):
                    groups = [tuple(t for t,m in zip(towns,sides) if m & bit) for bit in (1,2)]
                    if any(not g or len(g)>stops for g in groups):
                        continue
                    if any(m==3 and sum(totals[t].values())<2 for t,m in zip(towns,sides)):
                        continue
                    paths = [best(i,g) for i,g in enumerate(groups)]
                    cost = sum(p[3] for p in paths)
                    for t in towns:
                        times = [p[2][t] for p in paths if t in p[2]]
                        cost += min(times)*sum(totals[t].values())+max(times)-min(times)
                    if cost<old:
                        buckets[int(3 in sides)].append((old-cost,paths))
                for bucket in buckets:
                    for _,paths in sorted(bucket,key=lambda z:-z[0])[:4]:
                        yield dict(actors=actors,pair=pair,meet=meet,eta=eta,inbound=inbound,
                                   paths=paths,totals=totals,old=old,payload=payload,start=start)


def add_pattern(model,c,vehicles,roads):
    """Select a pair of tours and decide package counts jointly with all other tours."""
    x = model.new_bool_var("")
    pair,paths = c["pair"],c["paths"]
    for v in c["actors"]:
        vehicles[v].append(x)
    packs = [{t:{} for t in p[2]} for p in paths]
    saving = (c["old"]-sum(p[3] for p in paths))*x
    moved = []
    for t,items in c["totals"].items():
        for r,total in items.items():
            if not total:
                continue
            receivers = [i for i,cargo in enumerate(packs) if t in cargo]
            portions = []
            for i in receivers:
                part = total*x if len(receivers)==1 else model.new_int_var(0,total,"")
                portions.append(part)
                packs[i][t][r] = part
                saving -= paths[i][2][t]*part
            model.add(sum(portions)==total*x)
            for i,s in enumerate(pair):
                change = model.new_int_var(0,total,"")
                model.add_abs_equality(change,packs[i].get(t,{}).get(r,0)-s["stops"].get(t,{}).get(r,0)*x)
                moved.append((i,change))
    for i in range(len(pair)):
        model.add(sum(v for j,v in moved if i==j)>=x)
    model.add(saving>=x)
    for i,(s,p) in enumerate(zip(pair,paths)):
        cohort = s["cohort"] if s["cohort"] is not None else pair[0]["cohort"]
        for edge,amount in edge_load(s["legs"],list(s["stops"].values())).items():
            roads[cohort,edge].append(-amount*x)
        inbound = sum(kg(pack) for pack in s["stops"].values())
        for e in nx.utils.pairwise(c["inbound"][i]):
            roads[cohort,tuple(sorted(e))].append(inbound*x)
        load = sum(kg(pack) for pack in packs[i].values())
        model.add(load<=c["payload"]*x)
        for leg in p[1][:-1]:
            cargo = packs[i][leg[-1]]
            model.add(sum(cargo.values())>=x)
            for e in nx.utils.pairwise(leg):
                roads[cohort,tuple(sorted(e))].append(load)
            load = load-kg(cargo)
    return x,saving,packs


def extract(c,variables,solver):
    _,saving,packs = variables
    a,b = c["actors"][:2]
    pair = c["pair"]
    plans,delta,transfers = {},{},[]
    for i,v in enumerate(c["actors"]):
        s = pair[i]
        cohort = s["cohort"] if s["cohort"] is not None else pair[0]["cohort"]
        change = delta.setdefault(cohort,Counter())
        change.subtract(edge_load(s["legs"],list(s["stops"].values())))
        inbound = c["inbound"][i]
        for e in nx.utils.pairwise(inbound):
            change[tuple(sorted(e))] += sum(kg(pack) for pack in s["stops"].values())
        legs = c["paths"][i][1]
        cargo = [{r:int(solver.value(packs[i][leg[-1]].get(r,0))) for r in ITEMS} for leg in legs[:-1]]
        change.update(edge_load(legs,cargo))
        plans[v] = (inbound,legs,cargo)
    transfers = transfer_list(plans,{v:s["stops"] for v,s in zip(c["actors"],pair)},c["totals"])
    return dict(truck=a,other=b,loaded=bool(pair[1]["stops"]),meet=c["meet"],plans=plans,
                transfers=transfers,deltas=delta,gain=int(solver.value(saving)),eta=c["eta"],
                cohort=pair[0]["cohort"],arrival=pair[0]["arrival"])


def assignment_orders(actors,shared,site,paths,home):
    """Shortlist assignments in polynomial time for larger groups."""
    from scipy.optimize import linear_sum_assignment
    n = len(actors)
    if n<=4:
        yield from permutations(range(n))
        return
    last = [max(g,key=lambda t:paths[site][0][t]) for g in shared]
    costs = [[paths[t][0][home[v]] for t in last] for v in actors]
    _,columns = linear_sum_assignment(costs)
    for shift in range(3):
        yield tuple(int(columns[(i+shift)%n]) for i in range(n))


def groups(graph,now,end,home,idle,snaps,payload,stops):
    """Bound the group search by proximity, then compare alternative hubs and stop sets."""
    from itertools import combinations
    loaded = {v:s for v,s in snaps.items() if s["allow_transfer"]}
    if len(loaded)<2:
        return
    opened = nx.subgraph_view(graph,filter_edge=lambda a,b:not graph[a][b]["closed"])
    paths = dict(nx.all_pairs_dijkstra(opened,weight="minutes"))
    candidates = dict(loaded)
    for v,h in idle.items():
        candidates[v] = dict(stops={},legs=[],arrival=now,meet=h,cohort=None)
    seen = set()
    for lead,s in loaded.items():
        distances = paths[s["meet"]][0]
        neighbors = sorted((distances[p["meet"]],v) for v,p in candidates.items()
                           if v!=lead and p["meet"] in distances)
        core = [item for item in neighbors if item[1] in loaded]
        sizes = range(3,max(5,len(core)+2))
        if len(core)>=9:
            sizes = sorted({3,4,5,8,len(core)+1})
        for n in sizes:
            if n<=4:
                subsets = combinations(neighbors[:3 if len(core)>=9 else 4],n-1)
            else:
                subsets = [core[:n-1]]
            for near in subsets:
                actors = (lead,)+tuple(v for _,v in near)
                group = frozenset(actors)
                if group in seen or sum(v in idle for v in actors)>1:
                    continue
                seen.add(group)
                states = tuple(candidates[v] for v in actors)
                towns = sorted(set().union(*(set(p["stops"]) for p in states)))
                if len(towns)<n or any(t not in distances for t in towns+[home[v] for v in actors]):
                    continue
                total = {t:{r:sum(p["stops"].get(t,{}).get(r,0) for p in states) for r in ITEMS} for t in towns}
                old = 0
                for p in states:
                    elapsed = max(0,p["arrival"]-now)
                    for leg in p["legs"]:
                        elapsed += sum(graph.edges[e]["minutes"]+10000*graph.edges[e]["closed"]
                                       for e in nx.utils.pairwise(leg))
                        t = leg[-1]
                        if t in p["stops"]:
                            elapsed += 15
                            old += (elapsed+10000*(now+elapsed>end))*graph.nodes[t]["priority"]*sum(p["stops"][t].values())
                    old += elapsed

                def arrivals(node):
                    return [max(0,p["arrival"]-now)+paths[p["meet"]][0][node] for p in states]

                sites = sorted(distances,key=lambda m:max(arrivals(m))*n+sum(arrivals(m))+
                               sum(paths[m][0][t] for t in towns))[:3]
                for site in sites:
                    eta = arrivals(site)
                    start = max(eta)+10
                    if now+start>=end:
                        continue
                    ordered = sorted(towns,key=lambda t:(-kg(total[t]),paths[site][0][t]))
                    bundles = [[] for _ in actors]
                    for t in ordered:
                        ix = min((i for i in range(n) if len(bundles[i])<stops),
                                 key=lambda i:(len(bundles[i]),sum(kg(total[z]) for z in bundles[i])))
                        bundles[ix].append(t)
                    # Offer extra shared destinations to distribute heavy orders.
                    shared = [list(g) for g in bundles]
                    for t in ordered:
                        i = next(i for i,g in enumerate(bundles) if t in g)
                        if sum(kg(total[z]) for z in bundles[i])>payload:
                            free = [j for j,g in enumerate(shared) if j!=i and len(g)<stops]
                            if free:
                                shared[min(free,key=lambda j:sum(kg(total[z]) for z in shared[j]))].append(t)
                    choices = []
                    for order in assignment_orders(actors,shared,site,paths,home):
                        itineraries = []
                        for v,ix in zip(actors,order):
                            at,elapsed = site,start
                            legs,times = [],{}
                            for t in sorted(shared[ix],key=lambda t:paths[site][0][t]):
                                legs.append(paths[at][1][t])
                                elapsed += paths[at][0][t]+15
                                times[t] = graph.nodes[t]["priority"]*(elapsed+10000*(now+elapsed>end))
                                at = t
                            legs.append(paths[at][1][home[v]])
                            itineraries.append((0,legs,times,elapsed+paths[at][0][home[v]]))
                        lower = sum(p[3] for p in itineraries)+sum(
                            min(p[2][t] for p in itineraries if t in p[2])*sum(total[t].values()) for t in towns)
                        if lower<old:
                            choices.append((lower,itineraries))
                    for _,itineraries in sorted(choices,key=lambda z:z[0])[:3]:
                        yield dict(actors=actors,pair=states,meet=site,eta=eta,
                                   inbound=[paths[p["meet"]][1][site] for p in states],
                                   paths=itineraries,totals=total,old=old,payload=payload,start=start)


def transfer_list(plans,original,totals):
    actors = list(plans)
    flows = {}
    for t in totals:
        for r in ITEMS:
            net = {}
            for v in actors:
                after = sum(pack[r] for leg,pack in zip(plans[v][1],plans[v][2]) if leg[-1]==t)
                net[v] = after-original[v].get(t,{}).get(r,0)
            for donor in net:
                for receiver in net:
                    q = min(-net[donor],net[receiver])
                    if q>0:
                        flows.setdefault((donor,receiver,t),dict.fromkeys(ITEMS,0))[r] += q
                        net[donor] += q
                        net[receiver] -= q
            if any(net.values()):
                raise ValueError("Unbalanced meeting cargo")
    transfers = [(*k,amounts) for k,amounts in flows.items()]
    return transfers
