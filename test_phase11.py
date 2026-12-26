import unittest
from unittest.mock import patch

from live_fleet import group_demo, exchange_demo


class GroupTests(unittest.TestCase):
    def test_group_transfer(self):
        for count in (3,4):
            run = group_demo(False,count)
            self.assertEqual(len(run.pending[1]["plans"]),count)
            finish = run.meetings[0]["expected"]
            run.advance(finish-1)
            self.assertTrue(run.transfers)
            self.assertGreater(run.meetings[0]["remaining"],0)
            self.assertEqual(run.transit.total(),9*count)
            self.assertTrue(all(s["status"]=="Transferring" for s in run.vehicles.values()))
            run.advance(1)
            self.assertEqual(run.meetings[0]["completed"],finish)
            self.assertEqual(run.delivered.total(),0)
            self.assertTrue(all(s["kg"]<=run.payload for s in run.vehicles.values()))
            run.advance(260)
            self.assertEqual(run.idle,run.home)
            self.assertEqual(run.delivered.total(),9*count)
            self.assertEqual(run.transit.total(),0)

    def test_disruption_redirect(self):
        run=group_demo(False)
        run.roads(("J1","M"))
        self.assertEqual(run.meetings[0]["node"],"H")
        self.assertEqual(run.meetings[0]["expected"],41)
        run.advance(41)
        self.assertEqual(run.meetings[0]["status"],"Completed")
        self.assertTrue(all(t["junction"]=="H" for t in run.transfers))

    def test_manual_reschedule(self):
        run=group_demo(False)
        run.advance(18)
        self.assertFalse(run.reschedule_meeting(1,"not-a-node"))
        self.assertTrue(run.reschedule_meeting(1,"H",120))
        run.advance(129)
        self.assertTrue(run.transfers)
        self.assertGreater(run.meetings[0]["remaining"],0)
        run.advance(1)
        self.assertEqual(run.meetings[0]["completed"],148)
        self.assertFalse(run.cancel_meeting(1))
        self.assertEqual(run.meetings[0]["changes"],1)

    def test_cancel_mid_transfer(self):
        run=group_demo(False)
        run.advance(24)
        free=run.pending[1]["free"]["W1-1"]
        self.assertTrue(run.cancel_meeting(1))
        self.assertFalse(run.cancel_meeting(1))
        self.assertTrue(all(0<=n<=150 for n in free.values()))
        self.assertEqual(run.transit.total(),27)
        completed=list(run.transfers)
        self.assertTrue(completed)
        run.advance(300)
        self.assertEqual(run.transfers,completed)
        self.assertEqual(run.delivered.total(),27)
        self.assertEqual(run.idle,run.home)

    def test_timeout(self):
        run=exchange_demo(False)
        run.patience=30
        with patch.object(run.weather,"random",return_value=.99):
            run.roads(("V","M"))
            run.advance(45)
        self.assertEqual(run.meetings[0]["status"],"Cancelled")
        self.assertEqual(run.transit.total()+run.delivered.total(),18)
        run.roads(("V","M"))
        run.advance(300)
        self.assertEqual(run.delivered.total(),18)

    def test_vehicle_delay(self):
        run=group_demo(False)
        self.assertTrue(run.delay_truck("W1-1",30))
        self.assertEqual(run.meetings[0]["expected"],57)
        run.advance(57)
        self.assertEqual(run.meetings[0]["completed"],57)
        run=group_demo(False)
        run.delay_truck("W1-1",180)
        self.assertEqual(run.meetings[0]["status"],"Cancelled")

    def test_manual_relief_cancellation(self):
        from test_multistage import chain
        from live_fleet import LiveFleet
        run=LiveFleet(chain(),42,fleet=2,reserve=True,payload=20,closure=0)
        run.advance(10)
        self.assertTrue(run.reassign("W-1","W-2",{"B":{"Food":2}}))
        run.advance(5)
        self.assertTrue(run.cancel_meeting(1))
        run.advance(200)
        self.assertEqual(run.idle,run.home)
        self.assertEqual(run.delivered.total(),10)
        self.assertFalse(run.transfers)

    def test_controls(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_file("app.py",default_timeout=90).run()
        app.toggle(key="live_mode").set_value(True).run()
        app.button(key="group_demo").click().run()
        self.assertFalse(app.exception)
        run=app.session_state["live_run"][1]
        self.addCleanup(run.close)
        app.button(key="toggle_road").click().run()
        self.assertEqual(run.meetings[0]["node"],"H")
        app.button(key="reschedule_meeting").click().run()
        self.assertEqual(run.meetings[0]["changes"],2)
        app.button(key="cancel_meeting").click().run()
        self.assertFalse(run.pending)
        self.assertFalse(app.exception)
