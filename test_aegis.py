import unittest
from collections import Counter
import networkx as nx
from engine import generate, allocate, routes, metrics, ITEMS


class Tests(unittest.TestCase):
    def test_seed(self):
        self.assertTrue(nx.utils.graphs_equal(generate(), generate()))

    def test_known(self):
        g = generate(42, 1, 2, 100, 0, 100000)
        for method in ("Greedy", "LP"):
            self.assertAlmostEqual(metrics(g, allocate(g, routes(g), method))["coverage"], 1)
        g.nodes["W1"]["stock"] = dict(Food=0, Medical=1, Water=0)
        g.nodes["C1"]["priority"] = 2
        g.nodes["C2"]["priority"] = 1
        p = allocate(g, routes(g), "LP")
        self.assertEqual([(x["destination"],x["units"]) for x in p], [("C1",1)])

    def test_empty(self):
        for g in (generate(supply=0),generate(closures=100),generate(capacity=0)):
            for m in ("LP","Greedy"):
                self.assertFalse(allocate(g,routes(g),m))

    def test_constraints(self):
        for seed in range(20):
            g = generate(seed)
            paths = routes(g)
            scores = []
            for method in ("LP","Greedy"):
                plan = allocate(g,paths,method)
                scores.append(metrics(g,plan)["objective"])
                used = Counter()
                for p in plan:
                    r,q = p["resource"],p["units"]
                    for key in ("source","destination"):
                        used[p[key],r] += q
                    for a,b in nx.utils.pairwise(p["route"]):
                        self.assertFalse(g[a][b]["closed"])
                        used[tuple(sorted((a,b)))] += q*ITEMS[r][0]
                for n,d in g.nodes(data=True):
                    for r,q in d.get("stock",d.get("demand")).items():
                        self.assertLessEqual(used[n,r],q+1e-6)
                for a,b,d in g.edges(data=True):
                    self.assertLessEqual(used[tuple(sorted((a,b)))],d["capacity"]+1e-6)
            self.assertLessEqual(scores[0],scores[1]+1e-6)

    def test_dashboard(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file("app.py",default_timeout=60).run()
        self.assertFalse(app.exception)
        app.radio[0].set_value("Greedy").run()
        self.assertFalse(app.exception)
        app.slider[3].set_value(100).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value,"0.0%")
