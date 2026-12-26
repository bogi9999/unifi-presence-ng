"""Tests für die Abfrage der Clients im Dienst (Daemon). Aufruf: python3 -m unittest discover -s tests"""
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

NAS = {"mac": "aa:bb:cc:00:00:01", "type": "WIRED", "rx_bytes": 1}
ANNA = {"mac": "aa:bb:cc:00:00:02", "type": "WIRELESS", "ap_mac": "11:22:33:44:55:66", "signal": -55}
BEN = {"mac": "aa:bb:cc:00:00:03", "type": "WIRELESS", "ap_mac": "11:22:33:44:55:66", "signal": -60}
CLIENTS = [{"mac": NAS["mac"], "name": "NAS", "type": "WIRED"},
           {"mac": ANNA["mac"], "name": "Anna", "type": "WIRELESS", "group": "Eltern"},
           {"mac": BEN["mac"], "name": "Ben", "type": "WIRELESS", "group": "Kinder"}]


class PollTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.daemon = upng.Daemon()
        self.daemon.api = mock.Mock()
        self.daemon.api.access_point.side_effect = lambda mac: {"name": mac, "mac": mac}
        self.daemon.tracker.publish_fn = self.publish
        self.daemon.tracker.set_config({"topic": "t", "summaryTopic": "s", "wiredTimeout": 60, "clients": CLIENTS})

    def publish(self, topic, payload):
        self.sent.append((topic, json.loads(json.dumps(payload))))
        return True

    def poll(self, *active):
        self.sent.clear()
        self.daemon.api.active_clients.return_value = [upng.normalize_client(c) for c in active]
        self.daemon.poll_clients()
        return [p for topic, p in self.sent if topic == "s"]

    def test_first_poll_sends_one_complete_summary(self):
        summaries = self.poll(NAS, ANNA, BEN)
        self.assertEqual([(True, 2)], [(p["anyone"], p["count"]) for p in summaries])
        self.assertTrue(summaries[0]["groups"]["Eltern"]["anyone"])
        self.assertTrue(summaries[0]["groups"]["Kinder"]["anyone"])

    def test_first_poll_nobody_at_home(self):
        self.assertEqual([(False, 0)], [(p["anyone"], p["count"]) for p in self.poll(NAS)])

    def test_every_device_is_still_sent(self):
        self.poll(NAS, ANNA)
        self.assertEqual({"t/NAS": True, "t/Anna": True, "t/Ben": False},
                         {topic: p["connected"] for topic, p in self.sent if topic != "s"})

    def test_all_leave_between_two_polls(self):
        self.poll(NAS, ANNA, BEN)
        self.assertEqual([(False, 0)], [(p["anyone"], p["count"]) for p in self.poll(NAS)])
        self.assertEqual([], self.poll(NAS))

    def test_events_send_the_summary_immediately(self):
        self.poll(ANNA)
        self.sent.clear()
        self.daemon.tracker.event({"key": "EVT_WU_Disconnected", "user": ANNA["mac"]})
        self.assertEqual([False], [p["anyone"] for topic, p in self.sent if topic == "s"])

    def test_events_after_a_failed_poll(self):
        self.poll(ANNA)
        with mock.patch.object(self.daemon.tracker, "reconcile", side_effect=upng.UniFiError("x")):
            with self.assertRaises(upng.UniFiError):
                self.poll(ANNA)
        self.daemon.tracker.event({"key": "EVT_WU_Disconnected", "user": ANNA["mac"]})
        self.assertEqual([False], [p["anyone"] for topic, p in self.sent if topic == "s"])


class SleepTest(unittest.TestCase):
    def test_keepalive_while_waiting_for_the_controller(self):
        daemon = upng.Daemon()
        daemon.write_status = lambda force=False: None
        mqtt = upng.Mqtt({"host": "localhost", "port": 1883})
        mqtt.connected = True
        now = [1000000.0]
        mqtt.last_tx = now[0]
        pings = []

        def send(packet):
            pings.append(now[0])
            mqtt.last_tx = now[0]

        mqtt._send = send
        daemon.mqtt = mqtt
        with mock.patch.object(upng.time, "time", lambda: now[0]), \
                mock.patch.object(upng.time, "sleep", lambda s: now.__setitem__(0, now[0] + s)):
            self.assertEqual("timeout", daemon.sleep(300))
        gaps = [b - a for a, b in zip([1000000.0] + pings, pings + [now[0]])]
        self.assertLessEqual(max(gaps), mqtt.KEEPALIVE)


if __name__ == "__main__":
    unittest.main()
