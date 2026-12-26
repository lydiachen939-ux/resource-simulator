import unittest
import networkx as nx
from engine import generate
from multistage import tree,frontier,replay


def chain():
    g=nx.Graph()
    g.add_node("W",stock=dict(Food=10,Water=0,Medical=0))
    for t in ["A","B"]:
        g.add_node(t,demand=dict(Food=5,Water=0,Medical=0),priority=1)
    g.add_edge("W","A",capacity=20,minutes=30,km=10,closed=False)
    g.add_edge("A","B",capacity=10,minutes=30,km=10,closed=False)
    return g


class MultistageTests(unittest.TestCase):
    def test_decreasing_load(self):
        s=tree(chain(),42,3,0,0)
        for backend in ("SAT","SCIP"):
            plans,_=frontier(s,payload=20,refill=0,backend=backend)
            self.assertEqual(len(plans),1)
            p=plans[0]
            self.assertAlmostEqual(p["loss"],6.8,places=4)
            manifest,events,outcomes=replay(s,p,1,20,0)
            self.assertEqual([r["load_kg"] for r in manifest],[20,10,0])
            self.assertEqual([r["destination"] for r in manifest],["A","B","W"])
            self.assertEqual(len(outcomes),4)
            self.assertTrue(all(row["coverage"]==100 and row["busy"]==0 for row in outcomes))
            self.assertEqual([r["minute"] for r in events if r["branch"]=="R00"],[0,45,90,150])

    def test_capacity_and_common_history(self):
        s=tree(generate(1,1,3,closures=0,capacity=60),1,3,50,10)
        plans,_=frontier(s,fleet=2,payload=40,stops=3,breadth=0,seconds=1,points=3)
        self.assertTrue(plans)
        for before,after in zip(plans,plans[1:]):
            self.assertLess(before["loss"],after["loss"])
            self.assertLess(before["worst"],after["worst"])
        for p in plans:
            manifest,events,outcomes=replay(s,p,2,40,25)
            self.assertTrue(all(row["load_kg"]<=40 for row in manifest))
            self.assertAlmostEqual(sum(r["worst"] for r in outcomes)/4,p["worst"])
            def shared(leaf):
                return [e["location"] for e in events if e["branch"]==leaf and e["minute"]<720]
            self.assertEqual(shared("R00"),shared("R01"))
            self.assertTrue(all(o["in_transit"]==o["busy"]==0 for o in outcomes))

    def test_frontier_with_competing_priorities(self):
        g=chain()
        g.nodes["W"]["stock"]["Food"]=4
        g.nodes["A"]["priority"]=2
        states=tree(g,7,2,0,0)
        plans,_=frontier(states,payload=20,refill=0,points=3,backend="SCIP")
        self.assertGreaterEqual(len(plans),2)
        self.assertAlmostEqual(plans[0]["worst"],0)
        self.assertAlmostEqual(plans[-1]["worst"],40)
        self.assertLess(plans[0]["loss"],plans[-1]["loss"])

    def test_unreachable(self):
        g=chain()
        g["W"]["A"]["minutes"]=180
        states=tree(g,0,4,0,0)
        plans,_=frontier(states)
        self.assertEqual(len(plans),1)
        manifest,_,outcomes=replay(states,plans[0],1,600,25)
        self.assertFalse(manifest)
        self.assertEqual(len(outcomes),8)
        self.assertTrue(all(o["stock"]==12 and o["delivered"]==0 for o in outcomes))

    def test_ui(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=90).run()
        app.toggle(key="planning").set_value(True).run()
        app.toggle(key="tour_mode").set_value(True).run()
        next(s for s in app.selectbox if s.label=="Seconds per solve").set_value(1)
        app.button(key="solve_tours").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any(s.label=="Scenario history" for s in app.selectbox))
