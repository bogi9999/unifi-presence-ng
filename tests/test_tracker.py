"""Tests für die Anwesenheitslogik (Tracker). Aufruf: python3 -m unittest discover -s tests"""
import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

_DEV = tempfile.TemporaryDirectory()
os.environ["UPNG_DEVDIR"] = _DEV.name
_SPEC = importlib.util.spec_from_file_location(
    "unifi_presenceng", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "unifi_presenceng.py"))
upng = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(upng)

PHONE = "aa:bb:cc:00:00:01"
NAS = "aa:bb:cc:00:00:02"


class WirelessDelayTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000000.0
        patcher = mock.patch.object(upng.time, "time", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tracker(self, **cfg):
        self.sent = []

        def publish(topic, payload):
            self.sent.append((topic, json.loads(json.dumps(payload))))
            return True

        tracker = upng.Tracker(publish, lambda mac: {"name": mac, "mac": mac})
        tracker.set_config(dict({"topic": "t", "summaryTopic": "s", "wiredTimeout": 60, "clients": [
            {"mac": PHONE, "name": "Handy", "type": "WIRELESS"},
            {"mac": NAS, "name": "NAS", "type": "WIRED"}]}, **cfg))
        self.phone_online(tracker)
        return tracker

    @staticmethod
    def phone_online(tracker):
        tracker.update(upng.normalize_client(
            {"mac": PHONE, "type": "WIRELESS", "ap_mac": "11:22:33:44:55:66", "essid": "Home", "signal": -55}))

    @staticmethod
    def phone_event(tracker, action):
        tracker.event({"key": "EVT_WU_" + action, "user": PHONE})

    def after(self, tracker, seconds):
        self.now += seconds
        tracker.tick()
        return tracker.states[PHONE]["connected"]

    def anyone(self):
        return [p["anyone"] for topic, p in self.sent if topic == "s"]

    def test_without_delay_as_before(self):
        for cfg in ({}, {"wirelessDelay": 0}):
            tracker = self.tracker(**cfg)
            self.phone_event(tracker, "Disconnected")
            self.assertFalse(tracker.states[PHONE]["connected"])
            self.assertEqual([True, False], self.anyone())

    def test_short_interruption_is_not_reported(self):
        tracker = self.tracker(wirelessDelay=60)
        self.phone_event(tracker, "Disconnected")
        self.assertTrue(self.after(tracker, 36))
        self.phone_event(tracker, "Connected")
        self.assertTrue(self.after(tracker, 600))
        self.assertEqual([True], self.anyone())

    def test_absent_after_the_delay(self):
        tracker = self.tracker(wirelessDelay=60)
        self.phone_event(tracker, "Disconnected")
        self.assertTrue(self.after(tracker, 59))
        self.assertFalse(self.after(tracker, 1))
        self.assertEqual([True, False], self.anyone())
        self.assertEqual((-100, None), (tracker.states[PHONE]["signalDbm"], tracker.states[PHONE]["ssid"]))

    def test_polling_does_not_extend_the_delay(self):
        tracker = self.tracker(wirelessDelay=60)
        self.phone_event(tracker, "Disconnected")
        for _ in range(5):
            self.now += 10
            tracker.reconcile(set())
            tracker.tick()
            self.assertTrue(tracker.states[PHONE]["connected"])
        self.now += 10
        tracker.reconcile(set())
        self.assertFalse(self.after(tracker, 0))

    def test_missing_in_the_client_list(self):
        tracker = self.tracker(wirelessDelay=60)
        tracker.reconcile(set())
        self.assertTrue(self.after(tracker, 30))
        self.phone_online(tracker)
        tracker.reconcile({PHONE})
        self.assertTrue(self.after(tracker, 45))
        tracker.reconcile(set())
        self.assertTrue(self.after(tracker, 59))
        self.assertFalse(self.after(tracker, 1))

    def test_delay_changed_while_waiting(self):
        tracker = self.tracker(wirelessDelay=600)
        self.phone_event(tracker, "Disconnected")
        self.assertTrue(self.after(tracker, 30))
        tracker.set_config(dict(tracker.cfg, wirelessDelay=0))
        self.assertFalse(self.after(tracker, 0))

    def test_stays_absent(self):
        tracker = self.tracker(wirelessDelay=60)
        self.phone_event(tracker, "Disconnected")
        self.assertFalse(self.after(tracker, 60))
        self.phone_event(tracker, "Disconnected")
        tracker.reconcile(set())
        self.assertFalse(tracker.states[PHONE]["connected"])
        self.assertFalse(self.after(tracker, 30))

    def test_wired_devices_keep_their_own_timeout(self):
        tracker = self.tracker(wirelessDelay=600)
        tracker.update(upng.normalize_client({"mac": NAS, "type": "WIRED", "rx_bytes": 1}))
        self.assertTrue(tracker.states[NAS]["connected"])
        self.after(tracker, 61)
        self.assertFalse(tracker.states[NAS]["connected"])
        tracker.update(upng.normalize_client({"mac": NAS, "type": "WIRED", "rx_bytes": 2}))
        tracker.reconcile({PHONE})
        self.assertFalse(tracker.states[NAS]["connected"])


class ConfigTest(unittest.TestCase):
    def test_wireless_delay(self):
        with mock.patch.object(upng, "read_json") as read:
            for value, expected in ((None, 0), ("", 0), ("x", 0), (-5, 0), ("60", 60), (99999, 3600)):
                read.return_value = {"wirelessDelay": value}
                self.assertEqual(expected, upng.load_config()["wirelessDelay"], repr(value))
            read.return_value = {}
            self.assertEqual(0, upng.load_config()["wirelessDelay"])


if __name__ == "__main__":
    unittest.main()
