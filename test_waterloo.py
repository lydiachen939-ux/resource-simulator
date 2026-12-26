import unittest
import networkx as nx
from engine import generate, ITEMS, routes
from waterloo import PLACES


class WaterlooTests(unittest.TestCase):
    def test_regional_network(self):
        self.assertEqual(sum(v[0] for v in PLACES.values()),587165)
        for count in (1,2,3):
            g=generate(42,count,7,80,0,1200,15)
            self.assertTrue(nx.is_connected(g))
            self.assertEqual(len(routes(g)),7*count)
            for r in ITEMS:
                self.assertEqual(sum(d.get("stock",{}).get(r,0) for n,d in g.nodes(data=True)),
                                 round(.8*sum(g.nodes[n]["demand"][r] for n in PLACES)))
            other=generate(91,count,7,80,100,1200,15)
            self.assertEqual(set(g.edges),set(other.edges))
            self.assertFalse(routes(other))
            self.assertEqual(nx.get_node_attributes(g,"pos"),nx.get_node_attributes(other,"pos"))

    def test_region_switch(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=60).run()
        self.assertFalse(app.exception)
        self.assertIn("Waterloo Region",app.title[0].value)
        self.assertEqual(set(next(t.value["Municipality"] for t in app.dataframe if "Municipality" in t.value)),set(PLACES))
        app.toggle(key="regional").set_value(False).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value,"Emergency supply allocation")
