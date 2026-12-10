#!/usr/bin/env python3
"""Local multi-room telemetry server and building dashboard."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from presence_history import (
    build_daily_history,
    initialize_history_schema,
    record_presence_transition,
    resolve_timezone,
    was_offline,
)

NODE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
BOOT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ALLOWED_MOTIONS = {
    "still",
    "active",
    "walking",
    "sitting",
    "intense",
    "unknown",
}
MAX_BODY_BYTES = 8192
STATIC_DIRECTORY = Path(__file__).with_name("static")


class ValidationError(ValueError):
    """Raised when a telemetry message is invalid."""


def _bounded_string(
    payload: dict[str, Any], key: str, maximum: int
) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{key} must be a non-empty string")
    value = value.strip()
    if len(value) > maximum:
        raise ValidationError(f"{key} is too long")
    return value


def validate_telemetry(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValidationError("body must be a JSON object")

    node_id = _bounded_string(payload, "node_id", 64)
    if not NODE_ID_PATTERN.fullmatch(node_id):
        raise ValidationError("node_id contains unsupported characters")

    boot_id = _bounded_string(payload, "boot_id", 64)
    if not BOOT_ID_PATTERN.fullmatch(boot_id):
        raise ValidationError("boot_id contains unsupported characters")

    room_name = _bounded_string(payload, "room_name", 80)
    occupied = payload.get("occupied")
    if not isinstance(occupied, bool):
        raise ValidationError("occupied must be boolean")

    motion = _bounded_string(payload, "motion", 16).lower()
    if motion not in ALLOWED_MOTIONS:
        raise ValidationError("motion is not supported")

    confidence = payload.get("confidence")
    if isinstance(confidence, bool) or not isinstance(
        confidence, (int, float)
    ):
        raise ValidationError("confidence must be numeric")
    confidence = float(confidence)
    if not 0.0 <= confidence <= 1.0:
        raise ValidationError("confidence must be between 0 and 1")

    rssi = payload.get("rssi")
    if isinstance(rssi, bool) or not isinstance(rssi, int):
        raise ValidationError("rssi must be an integer")
    if not -127 <= rssi <= 0:
        raise ValidationError("rssi must be between -127 and 0")

    sequence = payload.get("sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int):
        raise ValidationError("sequence must be an integer")
    if not 0 <= sequence <= 0xFFFFFFFF:
        raise ValidationError("sequence is outside uint32 range")

    uptime_ms = payload.get("uptime_ms")
    if isinstance(uptime_ms, bool) or not isinstance(uptime_ms, int):
        raise ValidationError("uptime_ms must be an integer")
    if not 0 <= uptime_ms <= 0x7FFFFFFFFFFFFFFF:
        raise ValidationError("uptime_ms must be non-negative")

    firmware = payload.get("firmware", "unknown")
    if not isinstance(firmware, str) or len(firmware) > 64:
        raise ValidationError("firmware must be a short string")

    return {
        "node_id": node_id,
        "room_name": room_name,
        "boot_id": boot_id,
        "sequence": sequence,
        "occupied": occupied,
        "motion": motion,
        "confidence": confidence,
        "rssi": rssi,
        "uptime_ms": uptime_ms,
        "firmware": firmware,
    }


class TelemetryStore:
    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS rooms (
                    node_id TEXT PRIMARY KEY,
                    room_name TEXT NOT NULL,
                    boot_id TEXT,
                    sequence INTEGER,
                    occupied INTEGER NOT NULL DEFAULT 0,
                    motion TEXT NOT NULL DEFAULT 'unknown',
                    confidence REAL NOT NULL DEFAULT 0,
                    rssi INTEGER NOT NULL DEFAULT -127,
                    uptime_ms INTEGER NOT NULL DEFAULT 0,
                    firmware TEXT NOT NULL DEFAULT 'unknown',
                    expected INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    node_id TEXT NOT NULL,
                    room_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    value TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS events_created_at
                    ON events(created_at DESC);
                """
            )
            initialize_history_schema(self._connection)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def seed_rooms(self, rooms: list[dict[str, str]]) -> None:
        with self._lock, self._connection:
            for room in rooms:
                node_id = room.get("node_id", "")
                room_name = room.get("room_name", "")
                if not NODE_ID_PATTERN.fullmatch(node_id):
                    raise ValidationError(
                        f"invalid configured node_id: {node_id!r}"
                    )
                if not room_name or len(room_name) > 80:
                    raise ValidationError(
                        f"invalid room_name for {node_id!r}"
                    )
                self._connection.execute(
                    """
                    INSERT INTO rooms(node_id, room_name, expected)
                    VALUES (?, ?, 1)
                    ON CONFLICT(node_id) DO UPDATE SET
                        room_name = excluded.room_name,
                        expected = 1
                    """,
                    (node_id, room_name),
                )

    def ingest(
        self,
        payload: dict[str, Any],
        now: float | None = None,
        offline_after: float = 10,
    ) -> bool:
        telemetry = validate_telemetry(payload)
        timestamp = time.time() if now is None else now

        with self._lock, self._connection:
            previous = self._connection.execute(
                "SELECT * FROM rooms WHERE node_id = ?",
                (telemetry["node_id"],),
            ).fetchone()

            if (
                previous is not None
                and previous["boot_id"] == telemetry["boot_id"]
                and previous["sequence"] is not None
                and telemetry["sequence"] <= previous["sequence"]
            ):
                return False

            is_new = previous is None or previous["boot_id"] is None
            expected = int(previous["expected"]) if previous else 0
            old_occupied = bool(previous["occupied"]) if previous else False
            old_motion = previous["motion"] if previous else "unknown"
            reconnected = was_offline(previous, timestamp, offline_after)
            inferred_events = record_presence_transition(
                self._connection,
                previous=previous,
                telemetry=telemetry,
                timestamp=timestamp,
                offline_after=offline_after,
            )

            self._connection.execute(
                """
                INSERT INTO rooms(
                    node_id, room_name, boot_id, sequence, occupied,
                    motion, confidence, rssi, uptime_ms, firmware,
                    expected, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    room_name = excluded.room_name,
                    boot_id = excluded.boot_id,
                    sequence = excluded.sequence,
                    occupied = excluded.occupied,
                    motion = excluded.motion,
                    confidence = excluded.confidence,
                    rssi = excluded.rssi,
                    uptime_ms = excluded.uptime_ms,
                    firmware = excluded.firmware,
                    updated_at = excluded.updated_at
                """,
                (
                    telemetry["node_id"],
                    telemetry["room_name"],
                    telemetry["boot_id"],
                    telemetry["sequence"],
                    int(telemetry["occupied"]),
                    telemetry["motion"],
                    telemetry["confidence"],
                    telemetry["rssi"],
                    telemetry["uptime_ms"],
                    telemetry["firmware"],
                    expected,
                    timestamp,
                ),
            )

            events: list[tuple[str, str, float]] = inferred_events
            if is_new or reconnected:
                events.append(("node", "online", timestamp))
            effective_old_occupied = (
                False if reconnected else old_occupied
            )
            if (
                is_new
                or reconnected
                or effective_old_occupied != telemetry["occupied"]
            ):
                events.append(
                    (
                        "occupancy",
                        "occupied" if telemetry["occupied"] else "clear",
                        timestamp,
                    )
                )
            if is_new or reconnected or old_motion != telemetry["motion"]:
                events.append(("motion", telemetry["motion"], timestamp))

            self._connection.executemany(
                """
                INSERT INTO events(
                    node_id, room_name, event_type, value, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        telemetry["node_id"],
                        telemetry["room_name"],
                        event_type,
                        value,
                        event_timestamp,
                    )
                    for event_type, value, event_timestamp in events
                ],
            )
        return True

    def daily_history(
        self,
        *,
        building_name: str,
        timezone_name: str,
        offline_after: float,
        requested_date: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            return build_daily_history(
                self._connection,
                building_name=building_name,
                timezone_name=timezone_name,
                offline_after=offline_after,
                requested_date=requested_date,
                now=now,
            )

    def snapshot(
        self,
        *,
        building_name: str,
        offline_after: float,
        now: float | None = None,
        event_limit: int = 30,
    ) -> dict[str, Any]:
        timestamp = time.time() if now is None else now
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM rooms
                ORDER BY room_name COLLATE NOCASE, node_id
                """
            ).fetchall()
            event_rows = self._connection.execute(
                """
                SELECT node_id, room_name, event_type, value, created_at
                FROM events
                ORDER BY id DESC
                LIMIT ?
                """,
                (event_limit,),
            ).fetchall()

        rooms = []
        for row in rows:
            age = (
                None
                if row["updated_at"] is None
                else max(0.0, timestamp - row["updated_at"])
            )
            online = age is not None and age <= offline_after
            rooms.append(
                {
                    "node_id": row["node_id"],
                    "room_name": row["room_name"],
                    "online": online,
                    "occupied": online and bool(row["occupied"]),
                    "motion": row["motion"] if online else "unknown",
                    "confidence": row["confidence"] if online else 0.0,
                    "rssi": row["rssi"] if online else None,
                    "uptime_ms": row["uptime_ms"] if online else None,
                    "firmware": row["firmware"],
                    "last_seen_seconds": (
                        round(age, 1) if age is not None else None
                    ),
                }
            )

        online_count = sum(room["online"] for room in rooms)
        occupied_count = sum(room["occupied"] for room in rooms)
        offline_count = len(rooms) - online_count
        building_state = (
            "attention"
            if offline_count
            else ("occupied" if occupied_count else "clear")
        )
        return {
            "building_name": building_name,
            "generated_at": timestamp,
            "offline_after_seconds": offline_after,
            "summary": {
                "state": building_state,
                "total": len(rooms),
                "online": online_count,
                "offline": offline_count,
                "occupied": occupied_count,
                "clear": online_count - occupied_count,
            },
            "rooms": rooms,
            "events": [dict(row) for row in event_rows],
        }


@dataclass(frozen=True)
class ServerSettings:
    api_key: str
    building_name: str
    offline_after: float
    timezone_name: str = "UTC"


def make_handler(
    store: TelemetryStore, settings: ServerSettings
) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        server_version = "WiFiSensingDashboard/1.0"

        def log_message(self, message: str, *args: Any) -> None:
            print(
                f'{self.address_string()} - [{self.log_date_time_string()}] '
                f"{message % args}"
            )

        def _send_json(
            self, status: HTTPStatus, payload: dict[str, Any]
        ) -> None:
            encoded = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(encoded)

        def _send_static(self, filename: str, content_type: str) -> None:
            try:
                content = (STATIC_DIRECTORY / filename).read_bytes()
            except OSError:
                self._send_json(
                    HTTPStatus.NOT_FOUND, {"error": "not_found"}
                )
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self'; script-src 'self'",
            )
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self) -> None:  # noqa: N802
            parsed_url = urlparse(self.path)
            path = parsed_url.path
            if path == "/":
                self._send_static("index.html", "text/html; charset=utf-8")
            elif path == "/app.js":
                self._send_static(
                    "app.js", "text/javascript; charset=utf-8"
                )
            elif path == "/styles.css":
                self._send_static("styles.css", "text/css; charset=utf-8")
            elif path == "/history.css":
                self._send_static(
                    "history.css", "text/css; charset=utf-8"
                )
            elif path == "/history.js":
                self._send_static(
                    "history.js", "text/javascript; charset=utf-8"
                )
            elif path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
            elif path == "/api/v1/snapshot":
                self._send_json(
                    HTTPStatus.OK,
                    store.snapshot(
                        building_name=settings.building_name,
                        offline_after=settings.offline_after,
                    ),
                )
            elif path == "/api/v1/history":
                query = parse_qs(parsed_url.query, keep_blank_values=True)
                requested_date = query.get("date", [None])[0]
                try:
                    history = store.daily_history(
                        building_name=settings.building_name,
                        timezone_name=settings.timezone_name,
                        offline_after=settings.offline_after,
                        requested_date=requested_date,
                    )
                except ValueError as error:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "invalid_date", "detail": str(error)},
                    )
                    return
                self._send_json(HTTPStatus.OK, history)
            else:
                self._send_json(
                    HTTPStatus.NOT_FOUND, {"error": "not_found"}
                )

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/api/v1/telemetry":
                self._send_json(
                    HTTPStatus.NOT_FOUND, {"error": "not_found"}
                )
                return

            provided_key = self.headers.get("X-API-Key", "")
            if not provided_key.isascii() or not hmac.compare_digest(
                provided_key, settings.api_key
            ):
                self._send_json(
                    HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}
                )
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY_BYTES:
                self._send_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": "invalid_body_size"},
                )
                return

            try:
                payload = json.loads(self.rfile.read(length))
                accepted = store.ingest(
                    payload, offline_after=settings.offline_after
                )
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"error": "invalid_json"}
                )
                return
            except ValidationError as error:
                self._send_json(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    {"error": "invalid_telemetry", "detail": str(error)},
                )
                return

            self._send_json(
                HTTPStatus.ACCEPTED,
                {"accepted": accepted, "duplicate": not accepted},
            )

    return DashboardHandler


def load_config(path: Path) -> dict[str, Any]:
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"Cannot load config {path}: {error}") from error
    if not isinstance(config, dict):
        raise SystemExit("Config root must be a JSON object")
    return config


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the local Wi-Fi sensing building dashboard"
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument(
        "--database", type=Path, default=Path("data/building.db")
    )
    parser.add_argument(
        "--config", type=Path, default=Path("config.json")
    )
    return parser.parse_args()


def main() -> None:
    arguments = parse_arguments()
    api_key = os.environ.get("BUILDING_API_KEY", "")
    if len(api_key) < 16 or not all("!" <= char <= "~" for char in api_key):
        raise SystemExit(
            "Set BUILDING_API_KEY to a random value of at least 16 printable "
            "ASCII characters without spaces"
        )

    config = load_config(arguments.config)
    building_name = str(config.get("building_name", "WiFi Sensing Building"))
    offline_after = float(config.get("offline_after_seconds", 10))
    if not 3 <= offline_after <= 3600:
        raise SystemExit("offline_after_seconds must be between 3 and 3600")
    timezone_name = str(config.get("timezone", "UTC"))
    try:
        resolve_timezone(timezone_name)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    rooms = config.get("rooms", [])
    if not isinstance(rooms, list):
        raise SystemExit("rooms must be a JSON array")

    arguments.database.parent.mkdir(parents=True, exist_ok=True)
    store = TelemetryStore(arguments.database)
    store.seed_rooms(rooms)
    settings = ServerSettings(
        api_key=api_key,
        building_name=building_name,
        offline_after=offline_after,
        timezone_name=timezone_name,
    )
    server = ThreadingHTTPServer(
        (arguments.host, arguments.port), make_handler(store, settings)
    )
    print(
        f"Dashboard: http://{arguments.host}:{arguments.port} "
        f"({len(rooms)} configured rooms)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


if __name__ == "__main__":
    main()
