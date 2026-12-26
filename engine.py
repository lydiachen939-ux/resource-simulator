from random import Random
from math import dist
import networkx as nx
from scipy.optimize import linprog
from scipy.sparse import lil_matrix

# kg per unit, shortage penalty per unit
ITEMS = {"Food": (2, 100), "Water": (5, 150), "Medical": (1, 300)}


def distribute_stock(graph,hubs,towns,supply,rng):
    for item in ITEMS:
        total = round(sum(graph.nodes[t]["demand"][item] for t in towns) * supply / 100)
        weights = [rng.uniform(.5, 1.5) for h in hubs]
        previous = 0
        for i, hub in enumerate(hubs):
            cumulative = round(total * sum(weights[:i+1]) / sum(weights))
            graph.nodes[hub]["stock"][item] = cumulative - previous
            previous = cumulative


def generate(seed=42, warehouses=3, communities=10, supply=80, closures=15, capacity=1200, affected=None, profile="normal"):
    if affected is not None:
        from waterloo import regional_graph
        return regional_graph(seed, warehouses, supply, closures, capacity, affected, profile)
    rng = Random(seed)
    graph = nx.Graph()
    hubs = [f"W{i+1}" for i in range(warehouses)]
    towns = [f"C{i+1}" for i in range(communities)]
    for name in hubs + towns:
        graph.add_node(name, pos=(rng.uniform(0, 100), rng.uniform(0, 70)))
    for town in towns:
        pop = rng.randint(300, 1800)
        graph.nodes[town].update(population=pop, priority=rng.choice([1, 1, 2]),
                                 demand={r: round(pop * rng.uniform(.08, .16)) for r in ITEMS})
    for hub in hubs:
        graph.nodes[hub]["stock"] = {}
    distribute_stock(graph,hubs,towns,supply,rng)

    complete = nx.complete_graph(list(graph))
    for a, b in complete.edges:
        complete[a][b]["weight"] = dist(graph.nodes[a]["pos"], graph.nodes[b]["pos"])
    roads = nx.minimum_spanning_tree(complete)
    for a in complete:
        for b in sorted(complete[a], key=lambda b: complete[a][b]["weight"])[:3]:
            roads.add_edge(a, b)
    for a, b in roads.edges:
        km = round(complete[a][b]["weight"], 2)
        graph.add_edge(a, b, km=km, minutes=max(1, round(km*rng.uniform(1, 2))),
                       capacity=capacity, closed=rng.random() < closures / 100)
    return graph


def routes(graph):
    open_graph = nx.subgraph_view(graph, filter_edge=lambda a, b: not graph[a][b]["closed"])
    result = {}
    for hub, data in graph.nodes(data=True):
        if "stock" not in data:
            continue
        times, paths = nx.single_source_dijkstra(open_graph, hub, weight="minutes")
        for town, path in paths.items():
            if "demand" in graph.nodes[town]:
                edges = [tuple(sorted(e)) for e in nx.utils.pairwise(path)]
                km = sum(graph.edges[e]["km"] for e in edges)
                result[hub, town] = (times[town], km, edges, path)
    return result


def allocate(graph, paths, method):
    limits, options = {}, []
    for (hub, town), (minutes, km, edges, path) in paths.items():
        dest = graph.nodes[town]
        for item, (kg, penalty) in ITEMS.items():
            limits[hub, item] = graph.nodes[hub]["stock"][item]
            limits[town, item] = dest["demand"][item]
            usage = {(hub, item): 1, (town, item): 1}
            for edge in edges:
                limits[edge] = graph.edges[edge]["capacity"]
                usage[edge] = kg
            cost = .02 * km * kg
            benefit = penalty * dest["priority"] - cost
            options.append(((hub, town, item), usage, benefit, cost, minutes))
    if not options:
        return []
    if method == "Greedy":
        quantities = [0.] * len(options)
        def score(i):
            (_, town, item), _, benefit, _, minutes = options[i]
            return benefit * limits[town, item] / (1 + minutes)
        for i in sorted(range(len(options)), key=score, reverse=True):
            _, usage, benefit, _, _ = options[i]
            if benefit <= 0:
                continue
            qty = min(limits[k] / v for k, v in usage.items())
            quantities[i] = qty
            for k, v in usage.items():
                limits[k] -= qty * v
    elif method in ("LP", "Fair LP"):
        rows = {k: i for i, k in enumerate(limits)}
        matrix = lil_matrix((len(rows), len(options)))
        for j, (_, usage, *_rest) in enumerate(options):
            for k, v in usage.items():
                matrix[rows[k], j] = v
        objective = [-o[2] for o in options]
        if method == "Fair LP":
            # First maximize the minimum town fill, then minimize the original cost.
            # Exclude towns with no open path to avoid a trivial zero floor.
            towns = sorted({t for _,t in paths})
            offset = len(rows)
            matrix.resize((offset + len(towns), len(options)+1))
            for i,t in enumerate(towns):
                row = offset+i
                for j, ((_,dest,_), *_) in enumerate(options):
                    if dest == t:
                        matrix[row,j] = -1
                matrix[row,-1] = sum(graph.nodes[t]["demand"].values())
                limits["floor",t] = 0
            first = linprog([0]*len(options)+[-1], A_ub=matrix.tocsr(),
                            b_ub=list(limits.values()), method="highs")
            if not first.success:
                raise RuntimeError(first.message)
            matrix.resize((offset+len(towns), len(options)))
            for t in towns:
                limits["floor",t] = -first.x[-1]*sum(graph.nodes[t]["demand"].values())
        solution = linprog(objective, A_ub=matrix.tocsr(),
                           b_ub=list(limits.values()), method="highs")
        if not solution.success:
            raise RuntimeError(solution.message)
        quantities = solution.x
    else:
        raise ValueError(method)
    return [dict(source=h, destination=t, resource=r, units=float(q),
                 cost=float(q*cost), minutes=m, route=paths[h, t][3])
            for ((h, t, r), _, _, cost, m), q in zip(options, quantities) if q > 1e-8]


def metrics(graph, plan):
    demand = sum(sum(d.get("demand", {}).values()) for _, d in graph.nodes(data=True))
    penalty = sum(d["priority"] * ITEMS[r][1] * q for _, d in graph.nodes(data=True)
                  for r, q in d.get("demand", {}).items())
    saved = sum(graph.nodes[p["destination"]]["priority"] * ITEMS[p["resource"]][1]
                * p["units"] for p in plan)
    units = sum(p["units"] for p in plan)
    cost = sum(p["cost"] for p in plan)
    return dict(coverage=units/demand if demand else 1, unmet=demand-units,
                cost=cost, objective=cost+penalty-saved)
