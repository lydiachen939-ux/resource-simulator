import unittest
from collections import Counter
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import networkx as nx

import exchange
import membership
from live_fleet import parallel_demo


class ConcurrentExchange(unittest.TestCase):
    def test_shared_capacity_and_departure(self):
        run=parallel_demo(False,1)
        self.addCleanup(run.close)
        run.advance(30)
        self.assertEqual([m["transferred"] for m in run.meetings],[5,5])
        self.assertEqual(run.transfers[0]["junction"],"West hub")
        ledger=list(run.transfers)
        team=list(run.pending[1]["plans"])
        self.assertTrue(run.update_meeting(1,team[1:]))
        run.advance(350)
        self.assertEqual(run.transfers[:len(ledger)],ledger)
        self.assertEqual(run.delivered.total(),108)
        self.assertFalse(run.pending)
        work=Counter()
        for row in run.coordination:
            work[row["minute"]]+=row["handled"]
        self.assertEqual(max(work.values()),1)

    def test_join_only_holds_one_site(self):
        run=parallel_demo(True)
        self.addCleanup(run.close)
        run.advance(30)
        team=list(run.pending[1]["plans"])
        gate=Event()
        solve=membership.solve

        def delayed(**data):
            gate.wait(15)
            return solve(**data)

        with patch.object(membership,"solve",delayed):
            try:
                self.assertTrue(run.update_meeting(1,team+["West W1-2"]))
                run.advance(4)
                self.assertEqual([m["transferred"] for m in run.meetings],[10,18])
            finally:
                gate.set()
            run.updates[1][0].result(timeout=15)
            run.poll()
        self.assertIn("West W1-2",run.pending[1]["plans"])
        run.advance(300)
        self.assertEqual(run.delivered.total(),108)
        self.assertTrue(all(m["remaining"]==0 for m in run.meetings))

    def test_capacity_neutral_swap(self):
        graph=nx.Graph()
        graph.add_nodes_from("AB",priority=1)
        run=SimpleNamespace(graph=graph,payload=2,handling_rate=1,coordination=[],
                            now=10,vehicles={"a":{},"b":{}},transfers=[],log=lambda *a,**k:None)
        p: dict=dict(record=dict(id=1,remaining=2,transferred=0),meet="hub",
               original={"a":{"A":{"Food":1}},"b":{"B":{"Food":1}}},
               weights={"a":2,"b":2},service_minutes=10,credit=0,work=2,idle_minutes=0,
               transfers=[("a","b","A",{"Food":1}),("b","a","B",{"Food":1})])
        exchange.allocate(run,[p])
        self.assertEqual(p["credit"],1)
        self.assertFalse(run.transfers)
        run.now+=1
        exchange.allocate(run,[p])
        self.assertEqual(p["credit"],0)
        self.assertEqual(len(run.transfers),2)
        self.assertEqual(p["original"]["a"]["B"]["Food"],1)
        self.assertEqual(p["weights"],{"a":2,"b":2})
