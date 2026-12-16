import unittest

from demo import BUILDING, INTERVAL, OFFLINE, seed, tick
from server import TelemetryStore


class DemoTests(unittest.TestCase):
    def test_seed_and_next_handoff_use_real_history(self):
        store = TelemetryStore()
        self.addCleanup(store.close)
        now = 1_800_000_000.0
        start = seed(store, now)
        snapshot = store.snapshot(building_name=BUILDING, offline_after=OFFLINE, now=now)
        self.assertEqual(snapshot["summary"], {
            "state": "occupied", "total": 3, "online": 3, "offline": 0,
            "occupied": 1, "clear": 2,
        })
        for i in range(3):
            tick(store, start + i, now + (i + 1) * INTERVAL)
        snapshot = store.snapshot(building_name=BUILDING, offline_after=OFFLINE, now=now + 7)
        active = [room["node_id"] for room in snapshot["rooms"] if room["occupied"]]
        self.assertEqual(active, ["bedroom"])
        history = store.daily_history(
            building_name=BUILDING, timezone_name="UTC", offline_after=OFFLINE, now=now + 7
        )
        self.assertEqual(history["summary"]["occupied_seconds"], 25)
        self.assertEqual(history["summary"]["visits"], 5)
