from __future__ import annotations

import http.client
import json
import threading
import unittest

from server import (
    ServerSettings,
    TelemetryStore,
    ValidationError,
    make_handler,
    validate_telemetry,
)
from http.server import ThreadingHTTPServer


def telemetry(**overrides):
    message = {
        "node_id": "room-01",
        "room_name": "اتاق یک",
        "boot_id": "boot-a",
        "sequence": 1,
        "occupied": True,
        "motion": "walking",
        "confidence": 0.91,
        "rssi": -54,
        "uptime_ms": 12000,
        "firmware": "test",
    }
    message.update(overrides)
    return message


class ValidationTests(unittest.TestCase):
    def test_accepts_complete_message(self):
        result = validate_telemetry(telemetry())
        self.assertEqual(result["node_id"], "room-01")
        self.assertTrue(result["occupied"])

    def test_rejects_invalid_node_and_confidence(self):
        with self.assertRaises(ValidationError):
            validate_telemetry(telemetry(node_id="../room"))
        with self.assertRaises(ValidationError):
            validate_telemetry(telemetry(confidence=1.1))

    def test_rejects_boolean_numeric_fields(self):
        with self.assertRaises(ValidationError):
            validate_telemetry(telemetry(sequence=True))
        with self.assertRaises(ValidationError):
            validate_telemetry(telemetry(rssi=False))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = TelemetryStore()

    def tearDown(self):
        self.store.close()

    def test_seeded_room_is_offline_until_first_message(self):
        self.store.seed_rooms(
            [{"node_id": "room-01", "room_name": "اتاق یک"}]
        )
        snapshot = self.store.snapshot(
            building_name="Test", offline_after=10, now=100
        )
        self.assertEqual(snapshot["summary"]["offline"], 1)
        self.assertFalse(snapshot["rooms"][0]["online"])

    def test_ingest_deduplicates_sequence_within_boot(self):
        self.assertTrue(self.store.ingest(telemetry(), now=100))
        self.assertFalse(self.store.ingest(telemetry(), now=101))
        self.assertTrue(
            self.store.ingest(
                telemetry(boot_id="boot-b", sequence=0), now=102
            )
        )

    def test_snapshot_marks_stale_node_offline(self):
        self.store.ingest(telemetry(), now=100)
        online = self.store.snapshot(
            building_name="Test", offline_after=10, now=105
        )
        stale = self.store.snapshot(
            building_name="Test", offline_after=10, now=111
        )
        self.assertEqual(online["summary"]["occupied"], 1)
        self.assertEqual(stale["summary"]["offline"], 1)
        self.assertEqual(stale["summary"]["occupied"], 0)

    def test_state_changes_create_events(self):
        self.store.ingest(telemetry(), now=100)
        self.store.ingest(
            telemetry(sequence=2, occupied=False, motion="still"), now=101
        )
        snapshot = self.store.snapshot(
            building_name="Test", offline_after=10, now=101
        )
        values = [(item["event_type"], item["value"])
                  for item in snapshot["events"]]
        self.assertIn(("occupancy", "clear"), values)
        self.assertIn(("motion", "still"), values)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.store = TelemetryStore()
        settings = ServerSettings(
            api_key="test-secret-1234",
            building_name="Test Building",
            offline_after=10,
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

    def request(self, method, path, body=None, key=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=2
        )
        headers = {}
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if key is not None:
            headers["X-API-Key"] = key
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        return response.status, payload

    def test_health_and_snapshot_are_readable(self):
        status, health = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")

        status, snapshot = self.request("GET", "/api/v1/snapshot")
        self.assertEqual(status, 200)
        self.assertEqual(snapshot["building_name"], "Test Building")

    def test_telemetry_requires_api_key(self):
        status, payload = self.request(
            "POST", "/api/v1/telemetry", telemetry()
        )
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "unauthorized")

    def test_telemetry_round_trip(self):
        status, payload = self.request(
            "POST",
            "/api/v1/telemetry",
            telemetry(),
            key="test-secret-1234",
        )
        self.assertEqual(status, 202)
        self.assertTrue(payload["accepted"])

        _, snapshot = self.request("GET", "/api/v1/snapshot")
        self.assertEqual(snapshot["summary"]["occupied"], 1)
        self.assertEqual(snapshot["rooms"][0]["motion"], "walking")


if __name__ == "__main__":
    unittest.main()
