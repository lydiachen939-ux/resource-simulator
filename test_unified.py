import unittest
from collections import Counter

from engine import generate, ITEMS
from planning import futures
from simulation import simulate
from stochastic_fleet import evaluate, solve, inventory, requests


class UnifiedTests(unittest.TestCase):
    def test_shared_stock_and_replay(self):
        g = generate(6,1,3,closures=0,capacity=107)
        scenarios = list(futures(g,6,3,60,20))
        result = evaluate(g,scenarios,2,81,3000,50000)
        self.assertIn(result["status"],("Optimal","Feasible"))
        self.assertLessEqual(result["bound"],result["loss"]+1e-5)
        for i,f in enumerate(scenarios,1):
            used,served = Counter(),Counter()
            for j in [0,i]:
                roads = Counter()
                trucks = set()
                for truck,t,path,cargo in result["trips"][j]:
                    self.assertNotIn(truck,trucks)
                    trucks.add(truck)
                    kg = sum(q*ITEMS[r][0] for r,q in cargo.items())
                    self.assertLessEqual(kg,81)
                    for a,b in zip(path,path[1:]):
                        self.assertFalse((f if j else g)[a][b]["closed"])
                        edge = tuple(sorted((a,b)))
                        roads[edge] += kg
                        self.assertLessEqual(roads[edge],107)
                    for r,q in cargo.items():
                        self.assertIsInstance(q,int)
                        used[path[0],r] += q
                        served[t,r] += q
            self.assertTrue(used <= inventory(g))
            self.assertTrue(served <= requests(f))
            self.assertEqual(result["outcomes"][i-1]["delivered"],served.total())
            self.assertEqual(result["outcomes"][i-1]["stock"],inventory(g).total()-used.total())

    def test_return_boundary(self):
        for minutes,expected in [(172,2),(173,1),(346,0)]:
            g = generate(2,1,2,closures=0)
            for a,b in g.edges:
                g[a][b]["minutes"] = minutes
            result = evaluate(g,[g],1,20,2000,0)
            self.assertEqual(len(result["manifest"]),expected)

    def test_recourse(self):
        g = generate(3,1,2,closures=0)
        g.nodes["W1"]["stock"] = dict(Food=10,Water=0,Medical=0)
        for t in ["C1","C2"]:
            g.nodes[t]["priority"] = 2
            g.nodes[t]["demand"] = dict(Food=0,Water=1,Medical=0)
        branches = [(g,Counter({(t,"Food"):10})) for t in ["C1","C2"]]
        plan = solve(g,branches,{"V":"W1"},inventory(g),requests(g),20)
        self.assertEqual(plan["trips"][0],[])
        self.assertEqual([row[0][1] for row in plan["trips"][1:]],["C1","C2"])

    def test_rolling(self):
        g = generate(2,1,3,closures=0)
        h,events,f,d = simulate(g,2,24,1,100,policy="Stochastic MILP",samples=2)
        self.assertEqual([x["futures"] for x in d],[2,2,2,0])
        self.assertTrue(all(r["status"]=="Optimal" for r in d))
        self.assertGreater(h[-1]["delivered"],0)
        for i,row in enumerate(h):
            total = inventory(g).total()+sum(e["units"] for e in events if e["event"]=="Replenished" and e["minute"]<360*(i+1))
            self.assertEqual(row["stock"]+row["delivered"]+row["in_transit"],total)

    def test_ui(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file("app.py",default_timeout=60).run()
        app.toggle(key="planning").set_value(True).run()
        app.toggle(key="integer_mode").set_value(True).run()
        app.button(key="solve_integer").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric),3)
