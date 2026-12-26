import unittest
from engine import generate
from simulation import simulate


class FleetTests(unittest.TestCase):
    def test_balance(self):
        g = generate(5, 1, 3, closures=0)
        history, events, forecast, decisions = simulate(g,5,48,1,111,100,50)
        busy = set()
        inventory = sum(g.nodes["W1"]["stock"].values())
        cargo = 0
        for e in events:
            v = e["vehicle"]
            if e["event"] == "Dispatched":
                self.assertNotIn(v,busy)
                busy.add(v)
                self.assertLessEqual(e["kg"],111)
                inventory -= e["units"]
                cargo += e["units"]
            elif e["event"] == "Delivered":
                self.assertIn(v,busy)
                cargo -= e["units"]
            elif e["event"] == "Returned":
                busy.remove(v)
            elif e["event"] == "Replenished":
                inventory += e["units"]
        self.assertEqual(inventory,history[-1]["stock"])
        self.assertEqual(cargo,history[-1]["in_transit"])
        self.assertTrue({"Reopened","Closed","Replenished"} <= {e["event"] for e in events})
        self.assertEqual(len(decisions),8)

    def test_forecast(self):
        g = generate(capacity=0)
        history,_,data,_ = simulate(g,42,24,model="Last observation")
        self.assertEqual(history[-1]["delivered"],0)
        series = [x for x in data if x["town"]=="C1" and x["resource"]=="Food"]
        self.assertEqual(series[1]["predicted"],series[0]["actual"])
        self.assertEqual([x["actual"] for x in data],
                         [x["actual"] for x in simulate(g,42,24)[2]])

    def test_trip(self):
        g = generate(1,1,2,closures=0)
        for a,b,d in g.edges(data=True):
            d["minutes"] = 260
        history,events,_,decisions = simulate(g,1,12,1,200,100)
        self.assertEqual(decisions[1]["trips"],0)
        self.assertEqual(history[0]["busy"],1)
        self.assertEqual(next(e["minute"] for e in events if e["event"]=="Delivered"),275)
