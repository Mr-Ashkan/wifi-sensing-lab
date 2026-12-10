from __future__ import annotations

import http.client
import json
import threading
import unittest
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

from server import ServerSettings, TelemetryStore, make_handler


def at(hour: int, minute: int = 0, second: int = 0) -> float:
    return datetime(
        2026, 7, 30, hour, minute, second, tzinfo=timezone.utc
    ).timestamp()


def telemetry(sequence: int, occupied: bool, boot_id: str = "boot-a"):
    return {
        "node_id": "office",
        "room_name": "اتاق کار",
        "boot_id": boot_id,
        "sequence": sequence,
        "occupied": occupied,
        "motion": "active" if occupied else "still",
        "confidence": 0.9,
        "rssi": -50,
        "uptime_ms": sequence * 1000,
        "firmware": "test",
    }


class DailyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.store = TelemetryStore()
        self.store.seed_rooms(
            [{"node_id": "office", "room_name": "اتاق کار"}]
        )

    def tearDown(self):
        self.store.close()

    def test_records_entry_exit_duration_and_hourly_chart(self):
        self.store.ingest(
            telemetry(1, True), now=at(8), offline_after=7200
        )
        self.store.ingest(
            telemetry(2, False), now=at(9, 30), offline_after=7200
        )

        history = self.store.daily_history(
            building_name="Test",
            timezone_name="UTC",
            offline_after=7200,
            requested_date="2026-07-30",
            now=at(10),
        )

        self.assertEqual(history["summary"]["visits"], 1)
        self.assertEqual(history["summary"]["occupied_seconds"], 5400)
        self.assertEqual(history["summary"]["rooms_with_presence"], 1)
        self.assertEqual(history["hourly"][8]["occupied_room_minutes"], 60)
        self.assertEqual(history["hourly"][9]["occupied_room_minutes"], 30)
        self.assertEqual(len(history["sessions"]), 1)
        self.assertEqual(history["sessions"][0]["exit_reason"], "clear")
        self.assertFalse(history["sessions"][0]["open"])

    def test_offline_gap_closes_old_session_and_starts_new_visit(self):
        self.store.ingest(
            telemetry(1, True), now=at(8), offline_after=10
        )
        self.store.ingest(
            telemetry(2, True, boot_id="boot-b"),
            now=at(9),
            offline_after=10,
        )

        history = self.store.daily_history(
            building_name="Test",
            timezone_name="UTC",
            offline_after=10,
            requested_date="2026-07-30",
            now=at(9, 0, 5),
        )

        self.assertEqual(history["summary"]["visits"], 2)
        self.assertEqual(len(history["sessions"]), 2)
        reasons = {session["exit_reason"] for session in history["sessions"]}
        self.assertEqual(reasons, {"offline", "open"})
        offline = next(
            session
            for session in history["sessions"]
            if session["exit_reason"] == "offline"
        )
        self.assertEqual(offline["duration_seconds"], 10)

    def test_rejects_invalid_date_and_timezone(self):
        with self.assertRaises(ValueError):
            self.store.daily_history(
                building_name="Test",
                timezone_name="UTC",
                offline_after=10,
                requested_date="30-07-2026",
            )
        with self.assertRaises(ValueError):
            self.store.daily_history(
                building_name="Test",
                timezone_name="Mars/Olympus",
                offline_after=10,
            )


class HistoryApiTests(unittest.TestCase):
    def setUp(self):
        self.store = TelemetryStore()
        self.store.ingest(telemetry(1, True))
        settings = ServerSettings(
            api_key="test-secret-1234",
            building_name="Test Building",
            offline_after=10,
            timezone_name="UTC",
        )
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.store, settings)
        )
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.store.close()

    def get_json(self, path: str):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=2
        )
        connection.request("GET", path)
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        return response.status, payload

    def test_history_endpoint_and_date_validation(self):
        status, history = self.get_json("/api/v1/history")
        self.assertEqual(status, 200)
        self.assertEqual(history["timezone"], "UTC")
        self.assertEqual(len(history["hourly"]), 24)

        for date_value in ("not-a-date", "", "20260730", "2026-W31-4", "9999-12-31"):
            with self.subTest(date=date_value):
                status, error = self.get_json(f"/api/v1/history?date={date_value}")
                self.assertEqual(status, 400)
                self.assertEqual(error["error"], "invalid_date")


if __name__ == "__main__":
    unittest.main()
