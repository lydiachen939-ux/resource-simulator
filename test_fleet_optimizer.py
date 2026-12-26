import unittest
from collections import Counter

from live_fleet import LiveFleet
from fleet_optimizer import optimize
from test_multistage import chain


def fork():
    g=chain()
    g.remove_edges_from(list(g.edges))
    for a,b in [("W","J"),("J","A"),("J","B")]:
        g.add_edge(a,b,capacity=40,minutes=30,km=10,closed=False)
    return g


class FleetOptimizationTests(unittest.TestCase):
    def test_auto_split(self):
        run=LiveFleet(fork(),42,fleet=2,reserve=True,payload=20,closure=0,autonomous=True)
        run.advance(0)
        self.assertEqual(len(run.handoffs),1)
        run.advance(39)
        self.assertEqual(run.transit.total(),10)
        self.assertEqual(run.vehicles["W-2"]["kg"],8)
        run.advance(1)
        self.assertEqual([s["kg"] for s in run.vehicles.values()],[10,10])
        self.assertEqual(sum(r["Food"] for r in run.transfers),5)
        run.advance(45)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.transit.total(),0)
        run.advance(60)
        self.assertEqual(run.idle,run.home)
        self.assertEqual(sum(r["transfers"] for r in run.reviews),1)

    def test_partial(self):
        run=LiveFleet(chain(),42,fleet=2,reserve=True,payload=20,closure=0)
        run.advance(10)
        for invalid in (0,-1,6,2.5):
            self.assertFalse(run.reassign("W-1","W-2",{"B":{"Food":invalid}}))
        self.assertTrue(run.reassign("W-1","W-2",{"B":{"Food":2}}))
        run.advance(40)
        self.assertEqual(run.vehicles["W-1"]["kg"],16)
        self.assertEqual(run.vehicles["W-2"]["kg"],4)
        self.assertEqual(run.transit.total(),10)
        run.advance(200)
        self.assertEqual(run.delivered["B","Food"],5)
        self.assertEqual(run.delivered.total(),10)
        self.assertEqual(run.transit.total(),0)
        self.assertEqual(sum(r["Food"] for r in run.transfers),2)
        self.assertEqual(run.idle,run.home)

    def test_one_receiver_two_donors(self):
        g=fork()
        legs=[["J","A"],["A","J","B"],["B","J","W"]]
        group=dict(legs=legs,arrival=30,meet="J",stops={"A":{"Food":5},"B":{"Food":5}},
                   cohort=1,allow_transfer=True)
        chosen,_=optimize(g,0,720,{"v":"W","u":"W","r":"W"},{"r":"W"},
                          {"v":group,"u":group},{1:{tuple(sorted(e)):0 for e in g.edges}})
        self.assertEqual(len(chosen),1)
        self.assertEqual(chosen[0]["other"],"r")

    def test_stale_and_blocked(self):
        run=LiveFleet(fork(),42,fleet=2,reserve=True,payload=20,closure=0)
        run.advance(0)
        snaps,capacity=run.snapshot()
        answer=optimize(run.graph,0,run.end,run.home,run.idle,snaps,capacity)
        self.assertTrue(answer[0])
        run.roads(("J","A"))
        run.finish_review(answer,0,snaps,0)
        self.assertEqual(run.reviews[-1]["status"],"Stale")
        self.assertFalse(run.handoffs)
        self.assertEqual(run.transit.total(),10)
