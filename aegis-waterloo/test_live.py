import unittest
from unittest.mock import patch

from engine import generate
from live_fleet import LiveFleet
from test_multistage import chain


class LiveTests(unittest.TestCase):
    def test_detour_after_unloading(self):
        graph = chain()
        graph.add_node("J",pos=(35,40))
        for a,b in [("A","J"),("J","B")]:
            graph.add_edge(a,b,capacity=10,minutes=20,km=8,closed=False)
        for i,n in enumerate(graph):
            graph.nodes[n]["pos"]=(i*20,0)
        run = LiveFleet(graph,42,closure=0,payload=20)
        run.advance(15)
        self.assertEqual(run.position("W-1"),(10,0))
        self.assertEqual(len(run.manifest),2)
        run.roads(("A","B"))
        run.advance(30)
        self.assertEqual(run.delivered.total(),5)
        self.assertEqual(run.transit.total(),5)
        self.assertEqual(run.vehicles["W-1"]["kg"],10)
        self.assertTrue(any(e["event"]=="Rerouted" and e["location"]=="A → J → B" for e in run.events))
        run.advance(55)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.transit.total(),0)
        self.assertEqual(run.vehicles["W-1"]["status"],"Returning")
        run.advance(100)
        self.assertEqual(len(run.idle),1)
        self.assertFalse(graph["A"]["B"]["closed"])

    def test_blocked_and_released(self):
        run=LiveFleet(chain(),42,closure=0,payload=20)
        run.advance(10)
        run.roads(("A","B"))
        with patch.object(run.weather,"random",return_value=.99):
            run.advance(350)
        self.assertEqual(run.vehicles["W-1"]["status"],"Waiting")
        self.assertEqual(run.decisions[-1]["available"],0)
        self.assertEqual(run.decisions[-1]["tours"],0)
        self.assertEqual(run.transit.total(),5)
        run.roads(("A","B"))
        run.advance(110)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.idle,run.home)

    def test_conservation_and_horizon(self):
        run=LiveFleet(generate(7,1,3),7,hours=24,lookahead=3,stops=3,closure=15,refill=30)
        for i in range(48):
            run.advance(30)
            replenished = sum(e["units"] for e in run.events if e["event"]=="Restocked")
            self.assertEqual(run.initial.total()+replenished,
                             run.stock.total()+run.transit.total()+run.delivered.total())
            self.assertTrue(run.delivered+run.transit<=run.demand)
        self.assertEqual([d["periods"] for d in run.decisions],[3,3,2,1])
        self.assertEqual(run.now,1440)
        self.assertTrue(run.delivered.total()>0)
        run.advance(360)
        self.assertEqual(run.now,1440)

    def test_no_supply(self):
        run=LiveFleet(generate(supply=0),42,hours=12)
        run.advance(720)
        self.assertEqual(run.delivered.total(),0)
        self.assertEqual(run.idle,run.home)

    def test_live_controls(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=90).run()
        app.toggle(key="live_mode").set_value(True).run()
        app.button(key="start_live").click().run()
        self.assertFalse(app.exception)
        app.button(key="step_live").click().run()
        run=app.session_state["live_run"][1]
        self.assertEqual(run.now,15)
        app.button(key="toggle_road").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(run.now,15)
        app.button(key="play_live").click().run()
        self.assertTrue(app.session_state["playing"])
        app.button(key="play_live").click().run()
        self.assertFalse(app.session_state["playing"])
        app.button(key="next_live").click().run()
        self.assertEqual(run.now,360)
        self.assertEqual(len(run.decisions),2)
        self.assertFalse(app.exception)
