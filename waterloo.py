"""Offline Waterloo Region scenario. OSM street paths are precomputed."""
from random import Random
import networkx as nx
import gzip
import json
from pathlib import Path
from functools import lru_cache


@lru_cache(maxsize=2)
def network(profile):
    with gzip.open(Path(__file__).with_name(profile+".json.gz"),"rt",encoding="utf8") as f:
        return json.load(f)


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
# Shared capacity links, each backed by two directed street routes.
LINKS = [
    ("Wellesley","Woolwich"), ("Wellesley","Waterloo"),
    ("Wellesley","Wilmot"), ("Woolwich","Waterloo"),
    ("Wilmot","Waterloo"), ("Wilmot","Kitchener"),
    ("Wilmot","North Dumfries"), ("Waterloo","Kitchener"),
    ("Kitchener","North Dumfries"), ("Kitchener","Cambridge"),
    ("Cambridge","North Dumfries"),
    ("Central depot","Cambridge"), ("Central depot","Kitchener"),
    ("Central depot","North Dumfries"), ("Central depot","North depot"),
    ("North depot","Woolwich"), ("North depot","Waterloo"),
    ("North depot","Kitchener"), ("South depot","Cambridge"),
    ("South depot","North Dumfries"), ("South depot","Central depot"),
]


def regional_graph(seed, warehouses, supply, closures, capacity, affected, profile="normal"):
    from engine import ITEMS, distribute_stock
    roads = network(profile)
    rng = Random(seed)
    g = nx.Graph(region="Waterloo Region, Ontario", census_year=2021,
                 affected_per_thousand=affected, profile=profile,osm=roads['meta'])
    hubs = list(DEPOTS)[:warehouses]
    for h in hubs:
        g.add_node(h, pos=DEPOTS[h], stock={}, simulated=True)
    for name,(population,centre,pos) in PLACES.items():
        people = round(population*affected/1000)
        demand = {r:max(1, round(people*rng.uniform(.08,.16))) for r in ITEMS}
        g.add_node(name, pos=pos, centre=centre, population=population, affected=people,
                   priority=rng.choice([1,1,2]), demand=demand)
    distribute_stock(g, hubs, list(PLACES), supply, rng)
    for n in g:
        g.nodes[n]["lonlat"]=roads["sites"][n]
    for a,b in LINKS:
        if a in g and b in g:
            forward,reverse=roads["routes"][a][b],roads["routes"][b][a]
            km=round((forward["km"]+reverse["km"])/2,3)
            minutes=max(1,round((forward["seconds"]+reverse["seconds"])/120))
            g.add_edge(a,b,km=km,minutes=minutes,capacity=capacity,closed=rng.random()<closures/100)
    return g
