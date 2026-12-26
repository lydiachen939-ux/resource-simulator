"""Capacity-aware route repairs for trucks already carrying assigned packages."""
from itertools import permutations
import networkx as nx
from engine import ITEMS


def charge(balance,path,weight):
    for e in nx.utils.pairwise(path):
        balance[tuple(sorted(e))] -= weight


def shortest(graph,a,b,free=None,kg=0):
    def usable(u,v):
        return not graph[u][v]["closed"] and (not kg or free is not None and free[tuple(sorted((u,v)))]>=kg)
    try:
        return nx.shortest_path(nx.subgraph_view(graph,filter_edge=usable),a,b,weight="minutes")
    except nx.NetworkXNoPath:
        return None


def revise(graph,legs,packs,free):
    """Try every remaining stop order. Only the winning route replaces reservations."""
    weights = [sum(ITEMS[r][0]*q for r,q in c.items()) for c in packs]
    refunded = free.copy()
    kg = sum(weights)
    for path,w in zip(legs,weights):
        charge(refunded,path,-kg)
        kg -= w
    best = None
    for order in permutations(range(len(packs))):
        balance = refunded.copy()
        kg = sum(weights)
        node = legs[0][0]
        travel = 0
        paths = []
        for i in order:
            dest = legs[i][-1]
            path = shortest(graph,node,dest,balance,kg)
            if not path:
                break
            paths.append(path)
            charge(balance,path,kg)
            travel += sum(graph.edges[e]["minutes"] for e in nx.utils.pairwise(path))
            kg -= weights[i]
            node = dest
        completed = len(paths)
        if not completed:
            continue
        # Keep disconnected stops assigned and retry them when roads reopen.
        for i in order[completed:]:
            dest = legs[i][-1]
            path = nx.shortest_path(graph,node,dest,weight="minutes")
            paths.append(path)
            charge(balance,path,kg)
            kg -= weights[i]
            node = dest
        if any(q<0 for q in balance.values()):
            continue
        home = legs[-1][-1]
        back = shortest(graph,node,home) or nx.shortest_path(graph,node,home,weight="minutes")
        travel += sum(graph.edges[e]["minutes"] for e in nx.utils.pairwise(back))
        score = (-completed,travel)
        if best is None or score<best[0]:
            best = (score,paths+[back],[packs[i] for i in order],balance)
    if best is None:
        return legs,packs
    free.update(best[3])
    return best[1],best[2]
