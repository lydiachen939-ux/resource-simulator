import unittest
from collections import Counter
import networkx as nx
from engine import generate, ITEMS
from planning import frontier,futures
from simulation import simulate,detour


class PlanningTests(unittest.TestCase):
    def test_tradeoff(self):
        g = generate()
        scenarios = list(futures(g,42,6,60,15))
        plans = frontier(g,scenarios)
        self.assertGreater(len(plans),1)
        for a,b in zip(plans,plans[1:]):
            self.assertLess(a["loss"],b["loss"])
            self.assertLess(a["worst"],b["worst"])
        for plan in plans:
            for i,s in enumerate(scenarios,1):
                stock,served,loads = Counter(),Counter(),Counter()
                for p in plan["plans"]:
                    j = p["future"]
                    if j not in (0,i):
                        continue
                    q,r = p["units"],p["item"]
                    stock[p["warehouse"],r] += q
                    served[p["town"],r] += q
                    for e in nx.utils.pairwise(p["route"].split(" → ")):
                        edge = tuple(sorted(e))
                        self.assertFalse((s if j else g).edges[edge]["closed"])
                        loads[j,edge] += q*ITEMS[r][0]
                        self.assertLessEqual(loads[j,edge],g.edges[edge]["capacity"]+1e-5)
                for (h,r),q in stock.items():
                    self.assertLessEqual(q,g.nodes[h]["stock"][r]+1e-5)
                for (t,r),q in served.items():
                    self.assertLessEqual(q,s.nodes[t]["demand"][r]+1e-5)

    def test_no_routes(self):
        g = generate(closures=100)
        plans = frontier(g,futures(g,42,3,50,20))
        self.assertEqual(len(plans),1)
        self.assertEqual(plans[0]["coverage"],0)

    def test_detour(self):
        g = nx.Graph()
        g.add_node("W",stock=dict(Food=10,Water=0,Medical=0))
        g.add_node("T",demand=dict(Food=10,Water=10,Medical=10),priority=1)
        for a,b,m in [("W","A",70),("A","T",5),("A","B",10),("B","T",10)]:
            g.add_edge(a,b,minutes=m,km=m,capacity=20,closed=False)
        for seed in range(100):
            events = simulate(g,seed,6,1,20,50,hourly=True)[1]
            if any(e["event"]=="Rerouted" and e["minute"]==70 and e["kg"]==20 for e in events):
                break
        self.assertIn(105,[e["minute"] for e in events if e["event"]=="Delivered"])
        original = simulate(g,seed,6,1,20,50,hourly=True,reroute=False)[1]
        self.assertNotIn(105,[e["minute"] for e in original if e["event"]=="Delivered"])
        g["A"]["T"]["closed"]=True
        free = {tuple(sorted(e)):0 for e in g.edges}
        self.assertIsNone(detour(g,["A","T"],20,free))
        self.assertEqual(sum(free.values()),0)

    def test_ui(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file("app.py",default_timeout=60).run()
        app.toggle(key="planning").set_value(True).run()
        app.button(key="solve_plan").click().run()
        self.assertFalse(app.exception)
        app.selectbox(key="chosen_plan").set_value(2).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric),4)

