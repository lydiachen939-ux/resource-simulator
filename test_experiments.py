import unittest
from experiments import experiment, summarize, trial, STATIC, FLEET
from engine import generate, routes, allocate
from simulation import simulate


class ExperimentTests(unittest.TestCase):
    def test_floor(self):
        g = generate(4,1,2,closures=0,capacity=5000)
        g.nodes["W1"]["stock"] = dict(Food=100,Water=0,Medical=0)
        for t in ("C1","C2"):
            g.nodes[t]["demand"] = dict(Food=100,Water=0,Medical=0)
        g.nodes["C1"]["priority"] = 2
        values = [trial(g,4,m,12,1,600) for m in STATIC]
        self.assertEqual(values[1]["worst"],0)
        self.assertAlmostEqual(values[2]["worst"],50)
        self.assertAlmostEqual(values[2]["gini"],0)
        report = {}
        simulate(g,4,6,2,200,policy="Fair MILP",report=report)
        self.assertEqual(report["served"]["C2","Food"],50)

    def test_paired(self):
        for fleet in (False,True):
            df = experiment((42,1,3,80,15,1200),3,"Stock %",fleet)
            self.assertEqual(len(df),27)
            self.assertEqual(df.groupby("seed").demand.nunique().max(),1)
            self.assertTrue(df.coverage.between(0,100.00001).all())
            self.assertTrue((df.worst <= df.coverage+1e-6).all())
            s = summarize(df,80,75)
            self.assertTrue((s[s.level==80].change==0).all())
            self.assertTrue((s.low<=s.coverage).all())

    def test_closed(self):
        graph = generate(closures=100,capacity=0)
        for m in STATIC+FLEET:
            self.assertEqual(trial(graph,42,m,12,1,600)["coverage"],0)

    def test_lab(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file("app.py",default_timeout=60).run()
        app.toggle(key="lab_mode").set_value(True).run()
        app.number_input(key="count_False").set_value(2)
        app.button(key="run_lab").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric),3)
