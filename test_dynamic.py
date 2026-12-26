import unittest
from threading import Event
from unittest.mock import patch
from test_multistage import chain
from live_fleet import LiveFleet
from routing import revise


class DynamicTests(unittest.TestCase):
    def test_handoff(self):
        run = LiveFleet(chain(),42,fleet=2,reserve=True,closure=0,payload=20)
        run.advance(10)
        self.assertTrue(run.reassign("W-1","W-2"))
        self.assertFalse(run.reassign("W-1","W-2"))
        run.advance(39)
        self.assertEqual(run.vehicles["W-1"]["kg"],2)
        self.assertEqual(run.vehicles["W-2"]["kg"],18)
        self.assertEqual(run.transit.total(),10)
        run.advance(1)
        self.assertEqual(run.vehicles["W-1"]["kg"],0)
        self.assertEqual(run.vehicles["W-2"]["kg"],20)
        run.advance(200)
        self.assertEqual(run.idle,run.home)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.transit.total(),0)
        self.assertEqual([e["vehicle"] for e in run.events if e["event"]=="Delivered"],["W-2"]*2)

    def test_live_during_solver_and_stale_roads(self):
        gate = Event()
        entered = Event()
        original = LiveFleet.plan
        def blocked(snap):
            entered.set()
            gate.wait(15)
            return original(snap)
        run = LiveFleet(chain(),42,closure=0,payload=20,background=True)
        self.addCleanup(run.close)
        with patch.object(LiveFleet,"plan",blocked):
            run.advance(0)
            self.assertTrue(entered.wait(3))
            run.advance(20)
            self.assertEqual(run.now,20)
            self.assertTrue(run.optimizing)
            run.roads(("W","A"))
            gate.set()
            assert run.job is not None
            run.job[0].result(10)
            run.poll()
        self.assertEqual(run.stock.total(),10)
        self.assertEqual(run.idle,run.home)
        self.assertEqual(run.decisions[0]["status"],"Updated after validation")

    def test_stop_order_and_stale_revision(self):
        g=chain()
        g.remove_edge("W","A")
        for a,b,time in [("W","J",10),("J","A",10),("J","B",20),("J","K",20),("K","A",30)]:
            g.add_edge(a,b,capacity=20,minutes=time,km=time,closed=False)
        run=LiveFleet(g,42,payload=20,closure=0,background=True)
        self.addCleanup(run.close)
        run.advance(0)
        assert run.job is not None
        run.job[0].result(10)
        run.poll()
        self.assertEqual(run.vehicles["W-1"]["stops"],["A","B","W"])
        run.roads(("J","A"))
        gate=Event()
        def blocked(*args):
            gate.wait(10)
            return revise(*args)
        with patch("live_fleet.revise",blocked):
            run.advance(15)
            self.assertEqual(run.vehicles["W-1"]["status"],"Recalculating")
            run.roads(("J","K"))
            run.advance(5)
            self.assertEqual(run.now,20)
            gate.set()
            run.routes["W-1"][0].result(10)
            run.poll()
        self.assertTrue(run.optimizing)
        run.routes["W-1"][0].result(10)
        run.poll()
        self.assertEqual(run.vehicles["W-1"]["stops"],["B","A","W"])
        self.assertEqual(run.transit.total(),10)
        run.advance(35)
        self.assertEqual(run.delivered["B","Food"],5)
        self.assertEqual(run.vehicles["W-1"]["kg"],10)
        run.advance(150)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.home,run.idle)
