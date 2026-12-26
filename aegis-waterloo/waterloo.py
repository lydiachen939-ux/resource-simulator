"""Offline Waterloo Region scenario. Positions and corridors are schematic."""
from random import Random
import networkx as nx

# 2021 census population, representative centre, north-up diagram coordinates
PLACES = {
    "Kitchener": (256885, "Downtown", (53,37)),
    "Cambridge": (138479, "Galt", (83,14)),
    "Waterloo": (121436, "Uptown", (44,48)),
    "Woolwich": (26999, "Elmira", (48,69)),
    "Wilmot": (21429, "Baden", (19,30)),
    "Wellesley": (11318, "Wellesley village", (10,53)),
    "North Dumfries": (10619, "Ayr", (49,5)),
}
DEPOTS = {"Central depot":(66,29), "North depot":(60,55), "South depot":(72,9)}
# Representative connections, estimated km and nominal minutes. No routing service.
LINKS = [
    ("Wellesley","Woolwich",28,30), ("Wellesley","Waterloo",23,27),
    ("Wellesley","Wilmot",17,19), ("Woolwich","Waterloo",17,23),
    ("Wilmot","Waterloo",21,25), ("Wilmot","Kitchener",19,22),
    ("Wilmot","North Dumfries",29,31), ("Waterloo","Kitchener",4,12),
    ("Kitchener","North Dumfries",23,29), ("Kitchener","Cambridge",21,29),
    ("Cambridge","North Dumfries",16,20),
    ("Central depot","Cambridge",13,18), ("Central depot","Kitchener",8,14),
    ("Central depot","North Dumfries",19,23), ("Central depot","North depot",17,20),
    ("North depot","Woolwich",12,15), ("North depot","Waterloo",7,12),
    ("North depot","Kitchener",10,16), ("South depot","Cambridge",6,10),
    ("South depot","North Dumfries",12,15), ("South depot","Central depot",12,15),
]


def regional_graph(seed, warehouses, supply, closures, capacity, affected):
    from engine import ITEMS, distribute_stock
    rng = Random(seed)
    g = nx.Graph(region="Waterloo Region, Ontario", census_year=2021,
                 affected_per_thousand=affected, schematic=True)
    hubs = list(DEPOTS)[:warehouses]
    for h in hubs:
        g.add_node(h, pos=DEPOTS[h], stock={}, simulated=True)
    for name,(population,centre,pos) in PLACES.items():
        people = round(population*affected/1000)
        demand = {r:max(1, round(people*rng.uniform(.08,.16))) for r in ITEMS}
        g.add_node(name, pos=pos, centre=centre, population=population, affected=people,
                   priority=rng.choice([1,1,2]), demand=demand)
    distribute_stock(g, hubs, list(PLACES), supply, rng)
    for a,b,km,minutes in LINKS:
        if a in g and b in g:
            g.add_edge(a,b,km=km,minutes=minutes,capacity=capacity,closed=rng.random()<closures/100)
    return g
