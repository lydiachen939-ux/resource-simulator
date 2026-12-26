from copy import deepcopy
import unittest
from live_fleet import group_demo
from membership import prepare,solve,apply_update


class MembershipTests(unittest.TestCase):
    def test_large_group_and_idle_join(self):
        run=group_demo(False,12,True)
        team=list(run.pending[1]["plans"])
        self.assertEqual(len(team),12)
        self.assertTrue(run.update_meeting(1,team+["W1-2"],("W1-2","A","Food",3)))
        self.assertEqual(len(run.pending[1]["plans"]),13)
        run.advance(run.meetings[0]["expected"])
        self.assertEqual(sum(t["Food"] for t in run.transfers if t["receiver"]=="W1-2" and t["town"]=="A"),3)
        self.assertEqual(run.transit.total(),108)
        self.assertTrue(all(s["kg"]<=run.payload for s in run.vehicles.values()))
        run.advance(265)
        self.assertEqual(run.delivered.total(),108)
        self.assertEqual(run.home,run.idle)

    def test_departure_in_flight_and_repin(self):
        run=group_demo(False,6,True)
        run.autonomous=False
        run.advance(10)
        members=list(run.pending[1]["plans"])[1:]
        self.assertTrue(run.update_meeting(1,members))
        self.assertTrue(run.update_meeting(1,members,("W2-1","C","Food",3)))
        self.assertEqual(run.meetings[0]["changes"],2)
        run.advance(320)
        self.assertEqual(run.delivered.total(),54)
        self.assertEqual(run.idle,run.home)
        self.assertFalse(any("W1-1" in [t["donor"],t["receiver"]] for t in run.transfers))

    def test_auto_replacement(self):
        run=group_demo(False,6,True)
        run.delay_truck("W1-1",180)
        self.assertNotIn("W1-1",run.pending[1]["plans"])
        self.assertIn("W1-2",run.pending[1]["plans"])
        self.assertEqual(run.update_history[-1]["reason"],"Replace delayed truck")
        run.advance(360)
        self.assertEqual(run.delivered.total()+run.transit.total(),54)

    def test_rollback_and_active_revision(self):
        run=group_demo(False,6,True)
        p=run.pending[1]
        team=list(p["plans"])
        original=deepcopy(p["plans"])
        ledger=deepcopy(p["free"])
        self.assertFalse(run.update_meeting(1,team,("W1-1","A","Food",100)))
        self.assertEqual(p["free"],ledger)
        self.assertEqual(p["plans"],original)
        self.assertFalse(run.update_meeting(1,team[:1]))
        run.advance(30)
        self.assertEqual(p["record"]["status"],"Transferring")
        self.assertTrue(run.update_meeting(1,team[1:]))
        self.assertNotIn(team[0],run.pending[1]["plans"])

    def test_stale_answer(self):
        run=group_demo(False,3,True)
        team=list(run.pending[1]["plans"])+["W1-2"]
        token,_,data=prepare(run,1,team,None)
        result=solve(**data)
        self.assertIsNotNone(result)
        run.reschedule_meeting(1,"H")
        self.assertEqual(apply_update(run,(1,team,None,token,"Operator",0),result),"Stale")
        self.assertIn("W1-2",run.idle)
        self.assertEqual(run.meetings[0]["node"],"H")

    def test_cancel_after_join(self):
        run=group_demo(False,3,True)
        team=list(run.pending[1]["plans"])+["W1-2"]
        self.assertTrue(run.update_meeting(1,team))
        run.advance(8)
        self.assertTrue(run.cancel_meeting(1))
        run.advance(310)
        self.assertFalse(run.transfers)
        self.assertEqual(run.delivered.total(),27)
        self.assertEqual(run.idle,run.home)

    def test_disconnected_truck(self):
        run=group_demo(False,3)
        run.roads(("J1","M"))
        run.roads(("J1","H"))
        self.assertEqual(set(run.pending[1]["plans"]),{"W2-1","W3-1"})
        run.advance(run.meetings[0]["expected"])
        self.assertEqual(run.meetings[0]["status"],"Completed")
        self.assertEqual(run.vehicles["W1-1"]["status"],"Awaiting route")
        run.roads(("J1","H"))
        run.advance(310)
        self.assertEqual(run.delivered.total(),27)

    def test_dashboard(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=90).run()
        app.toggle(key="live_mode").set_value(True).run()
        app.button(key="large_demo").click().run()
        self.assertFalse(app.exception)
        run=app.session_state["live_run"][1]
        self.addCleanup(run.close)
        widget=next(w for w in app.multiselect if w.label=="Meeting participants")
        widget.select("W1-2").run()
        app.button(key="rebalance").click().run()
        self.assertFalse(app.exception)
        if run.updates:
            run.updates[1][0].result(timeout=15)
        app.run()
        self.assertFalse(app.exception)
        self.assertIn("W1-2",run.pending[1]["plans"])

