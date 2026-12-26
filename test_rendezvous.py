import networkx as nx
from live_fleet import LiveFleet
from fleet_optimizer import optimize


def scenario():
    g=nx.Graph()
    for n in ["L","R"]:
        g.add_node(n,stock=dict(Food=10,Water=0,Medical=0))
    for n in ["A","B","C"]:
        g.add_node(n,demand=dict(Food=10,Water=0,Medical=0),priority=1)
    for a,b,m in [("L","U",5),("R","V",10),("U","M",15),("V","M",20),
                  ("M","A",30),("M","B",30),("M","C",40)]:
        g.add_edge(a,b,minutes=m,km=m,capacity=100,closed=False)
    run=LiveFleet(g,42,closure=0,payload=20,stops=3)
    tours=[]
    for hub,order,amounts in [("L","BCA",[3,4,3]),("R","AB",[4,4])]:
        route = [hub,*order,hub]
        legs = [nx.shortest_path(g,a,b) for a,b in zip(route,route[1:])]
        tours.append((hub+"-1",legs,[dict(Food=q,Water=0,Medical=0) for q in amounts]))
    run.plan=lambda:(tours,"Test",1)
    run.advance(0)
    return run


import unittest
from unittest.mock import patch
from live_fleet import exchange_demo


class RendezvousTests(unittest.TestCase):
    def test_two_way_split(self):
        run=exchange_demo(False)
        self.assertEqual(run.meetings[0]["node"],"M")
        self.assertTrue(run.meetings[0]["two_way"])
        run.advance(20)
        self.assertEqual(run.vehicles["L-1"]["status"],"At rendezvous")
        self.assertEqual(run.vehicles["R-1"]["status"],"Rendezvous")
        run.advance(19)
        self.assertTrue(run.transfers)
        self.assertGreater(run.meetings[0]["remaining"],0)
        self.assertEqual(run.transit.total(),18)
        self.assertEqual(run.delivered.total(),0)
        run.advance(1)
        self.assertEqual(run.meetings[0]["completed"],40)
        self.assertEqual({t["donor"] for t in run.transfers},{"L-1","R-1"})
        self.assertTrue(any(t["town"]=="C" and 0<t["Food"]<4 for t in run.transfers))
        self.assertEqual(sum(v["kg"] for v in run.vehicles.values()),36)
        self.assertTrue(all(v["kg"]<=20 for v in run.vehicles.values()))
        run.advance(300)
        self.assertEqual([run.delivered[t,"Food"] for t in "ABC"],[7,7,4])
        self.assertEqual(run.transit.total(),0)
        self.assertEqual(run.idle,run.home)

    def test_delayed_approach(self):
        run=exchange_demo(False)
        run.roads(("V","M"))
        with patch.object(run.weather,"random",return_value=.9):
            run.advance(70)
        self.assertFalse(run.transfers)
        self.assertEqual(run.vehicles["R-1"]["status"],"Waiting")
        run.roads(("V","M"))
        run.advance(30)
        self.assertEqual(run.meetings[0]["completed"],100)
        run.advance(220)
        self.assertEqual(run.delivered.total(),18)

    def test_stale_loaded_partner(self):
        run=scenario()
        snaps,capacity=run.snapshot()
        answer=optimize(run.graph,0,run.end,run.home,{},snaps,capacity,20,3)
        self.assertTrue(answer[0][0]["loaded"])
        run.advance(6)
        run.finish_review(answer,0,snaps,0)
        self.assertEqual(run.reviews[-1]["status"],"Stale")
        self.assertFalse(run.meetings)

    def test_no_double_booking(self):
        run=scenario()
        snaps,capacity=run.snapshot()
        home=run.home.copy()
        for n in range(2):
            for v in list(run.home):
                home[v+str(n)]=home[v]
                snaps[v+str(n)]=snaps[v]
        answer,_=optimize(run.graph,0,run.end,home,{},snaps,capacity,20,3)
        trucks=[v for o in answer for v in (o["truck"],o["other"]) if v]
        self.assertEqual(len(trucks),len(set(trucks)))
        self.assertTrue(any(o.get("loaded") for o in answer))

    def test_dashboard(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=90).run()
        app.toggle(key="live_mode").set_value(True).run()
        app.button(key="demo_exchange").click().run()
        self.assertFalse(app.exception)
        run=app.session_state["live_run"][1]
        self.addCleanup(run.close)
        for _ in range(3):
            app.button(key="step_live").click().run()
        self.assertEqual(run.meetings[0]["completed"],40)
        self.assertFalse(app.exception)
