import json
import unittest

from engine import generate
from street_map import geojson, moving_point
from waterloo import LINKS, network


class StreetTests(unittest.TestCase):
    def test_directed_paths(self):
        base=network("normal")
        peak=network("peak")
        self.assertGreater(base["meta"]["arcs"],100000)
        for x,y in LINKS:
            for a,b in ((x,y),(y,x)):
                road=base["routes"][a][b]
                pts=road["points"]
                self.assertEqual(pts[0][:2],base["sites"][a])
                self.assertEqual(pts[-1][:2],base["sites"][b])
                self.assertTrue(all(u[2]<v[2] for u,v in zip(pts,pts[1:])))
                self.assertGreater(peak["routes"][a][b]["seconds"],road["seconds"])
                self.assertTrue(8<3600*road["km"]/road["seconds"]<110)
                self.assertAlmostEqual(sum(p[1] for p in road["steps"]),road["km"],delta=.03)

    def test_timed_geometry(self):
        line=[[0,0,0],[1,0,40],[1,2,60]]
        self.assertEqual(moving_point(line,.5),([.75,0],1))
        self.assertEqual(moving_point(line,1),([1,2],2))

    def test_export_and_scenario(self):
        g=generate(42,3,7,80,100,1200,15,"peak")
        data=json.loads(geojson(g))
        self.assertEqual(len(data["features"]),42)
        for f in data["features"]:
            self.assertTrue(f["properties"]["closed"])
            self.assertEqual(f["properties"]["profile"],"peak")
            self.assertEqual(len(f["geometry"]["coordinates"][0]),2)
        self.assertGreater(g["Kitchener"]["Waterloo"]["minutes"],
                           generate(42,3,7,80,0,1200,15)["Kitchener"]["Waterloo"]["minutes"])

    def test_inspect(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=60).run()
        app.checkbox(key="tiles").uncheck()
        app.checkbox(key="peak").check()
        app.selectbox(key="inspect_corridor").select(("Waterloo","Kitchener")).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Waterloo → Kitchener" in m.value for m in app.markdown))
