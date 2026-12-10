"""Presence-session storage and daily aggregation helpers."""

from __future__ import annotations

import sqlite3
import time
from datetime import (
    date,
    datetime,
    time as datetime_time,
    timedelta,
    timezone as fixed_timezone,
    tzinfo,
)
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def initialize_history_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS presence_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id TEXT NOT NULL,
            room_name TEXT NOT NULL,
            entered_at REAL NOT NULL,
            exited_at REAL,
            exit_reason TEXT,
            entry_confidence REAL NOT NULL DEFAULT 0,
            exit_confidence REAL
        );

        CREATE INDEX IF NOT EXISTS sessions_node_open
            ON presence_sessions(node_id, exited_at);
        CREATE INDEX IF NOT EXISTS sessions_entered_at
            ON presence_sessions(entered_at);
        """
    )


def was_offline(
    previous: sqlite3.Row | None,
    timestamp: float,
    offline_after: float,
) -> bool:
    return (
        previous is not None
        and previous["updated_at"] is not None
        and timestamp - float(previous["updated_at"]) > offline_after
    )


def _close_open_session(
    connection: sqlite3.Connection,
    *,
    node_id: str,
    exited_at: float,
    reason: str,
    confidence: float | None,
) -> None:
    connection.execute(
        """
        UPDATE presence_sessions
        SET exited_at = ?, exit_reason = ?, exit_confidence = ?
        WHERE id = (
            SELECT id
            FROM presence_sessions
            WHERE node_id = ? AND exited_at IS NULL
            ORDER BY id DESC
            LIMIT 1
        )
        """,
        (exited_at, reason, confidence, node_id),
    )


def record_presence_transition(
    connection: sqlite3.Connection,
    *,
    previous: sqlite3.Row | None,
    telemetry: dict[str, Any],
    timestamp: float,
    offline_after: float,
) -> list[tuple[str, str, float]]:
    """Update sessions and return inferred timeline events."""
    initial = previous is None or previous["boot_id"] is None
    stale = was_offline(previous, timestamp, offline_after)
    old_occupied = bool(previous["occupied"]) if previous else False
    inferred_events: list[tuple[str, str, float]] = []

    if stale and old_occupied:
        inferred_exit = min(
            timestamp, float(previous["updated_at"]) + offline_after
        )
        _close_open_session(
            connection,
            node_id=telemetry["node_id"],
            exited_at=inferred_exit,
            reason="offline",
            confidence=None,
        )
        inferred_events.extend(
            [
                ("node", "offline", inferred_exit),
                ("occupancy", "clear", inferred_exit),
            ]
        )

    effective_old_occupied = False if stale else old_occupied
    if telemetry["occupied"] and (initial or not effective_old_occupied):
        connection.execute(
            """
            INSERT INTO presence_sessions(
                node_id, room_name, entered_at, entry_confidence
            ) VALUES (?, ?, ?, ?)
            """,
            (
                telemetry["node_id"],
                telemetry["room_name"],
                timestamp,
                telemetry["confidence"],
            ),
        )
    elif (
        not telemetry["occupied"]
        and effective_old_occupied
        and not initial
    ):
        _close_open_session(
            connection,
            node_id=telemetry["node_id"],
            exited_at=timestamp,
            reason="clear",
            confidence=telemetry["confidence"],
        )

    return inferred_events


def resolve_timezone(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as error:
        fallbacks = {
            "UTC": fixed_timezone.utc,
            "Etc/UTC": fixed_timezone.utc,
            "Asia/Tehran": fixed_timezone(
                timedelta(hours=3, minutes=30), "Asia/Tehran"
            ),
        }
        if name in fallbacks:
            return fallbacks[name]
        raise ValueError(f"unknown timezone: {name}") from error


def _iso(timestamp: float, timezone: tzinfo) -> str:
    return datetime.fromtimestamp(timestamp, timezone).isoformat(
        timespec="seconds"
    )


def build_daily_history(
    connection: sqlite3.Connection,
    *,
    building_name: str,
    timezone_name: str,
    offline_after: float,
    requested_date: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    timestamp = time.time() if now is None else now
    timezone = resolve_timezone(timezone_name)
    if requested_date is not None:
        try:
            selected_date = date.fromisoformat(requested_date)
        except ValueError as error:
            raise ValueError("date must use YYYY-MM-DD format") from error
        if requested_date != selected_date.isoformat():
            raise ValueError("date must use YYYY-MM-DD format")
    else:
        selected_date = datetime.fromtimestamp(timestamp, timezone).date()

    if selected_date == date.max:
        raise ValueError("date is outside the supported range")
    day_start_local = datetime.combine(
        selected_date, datetime_time.min, timezone
    )
    day_end_local = datetime.combine(
        selected_date + timedelta(days=1), datetime_time.min, timezone
    )
    day_start = day_start_local.timestamp()
    day_end = day_end_local.timestamp()

    room_rows = connection.execute(
        """
        SELECT node_id, room_name, occupied, updated_at
        FROM rooms
        ORDER BY room_name COLLATE NOCASE, node_id
        """
    ).fetchall()
    room_state = {row["node_id"]: row for row in room_rows}
    session_rows = connection.execute(
        """
        SELECT id, node_id, room_name, entered_at, exited_at,
               exit_reason, entry_confidence, exit_confidence
        FROM presence_sessions
        WHERE entered_at < ?
          AND (exited_at IS NULL OR exited_at > ?)
        ORDER BY entered_at DESC, id DESC
        """,
        (day_end, day_start),
    ).fetchall()

    room_summaries: dict[str, dict[str, Any]] = {
        row["node_id"]: {
            "node_id": row["node_id"],
            "room_name": row["room_name"],
            "visits": 0,
            "occupied_seconds": 0,
            "first_entry": None,
            "last_exit": None,
        }
        for row in room_rows
    }
    hourly_seconds = [0.0] * 24
    sessions: list[dict[str, Any]] = []
    total_visits = 0
    total_seconds = 0.0

    for row in session_rows:
        node_id = row["node_id"]
        state = room_state.get(node_id)
        room = room_summaries.setdefault(
            node_id,
            {
                "node_id": node_id,
                "room_name": row["room_name"],
                "visits": 0,
                "occupied_seconds": 0,
                "first_entry": None,
                "last_exit": None,
            },
        )
        entered_at = float(row["entered_at"])
        actual_exit = (
            float(row["exited_at"]) if row["exited_at"] is not None else None
        )
        open_and_online = False
        if actual_exit is None:
            updated_at = (
                float(state["updated_at"])
                if state is not None and state["updated_at"] is not None
                else entered_at
            )
            online = timestamp - updated_at <= offline_after
            open_and_online = (
                online and state is not None and bool(state["occupied"])
            )
            effective_exit = (
                timestamp
                if open_and_online
                else min(timestamp, updated_at + offline_after)
            )
            exit_reason = "open" if open_and_online else "offline"
        else:
            effective_exit = actual_exit
            exit_reason = row["exit_reason"] or "clear"

        clipped_start = max(entered_at, day_start)
        clipped_end = min(effective_exit, day_end, timestamp)
        duration = max(0.0, clipped_end - clipped_start)
        if duration <= 0:
            continue

        if day_start <= entered_at < day_end:
            room["visits"] += 1
            total_visits += 1
        room["occupied_seconds"] += int(round(duration))
        total_seconds += duration

        entry_iso = _iso(entered_at, timezone)
        exit_iso = (
            None if open_and_online else _iso(effective_exit, timezone)
        )
        if room["first_entry"] is None or entry_iso < room["first_entry"]:
            room["first_entry"] = entry_iso
        if exit_iso and (
            room["last_exit"] is None or exit_iso > room["last_exit"]
        ):
            room["last_exit"] = exit_iso

        sessions.append(
            {
                "id": row["id"],
                "node_id": node_id,
                "room_name": row["room_name"],
                "entered_at": entry_iso,
                "exited_at": exit_iso,
                "exit_reason": exit_reason,
                "open": open_and_online,
                "duration_seconds": int(round(duration)),
                "entry_confidence": row["entry_confidence"],
                "exit_confidence": row["exit_confidence"],
            }
        )

        for hour in range(24):
            hour_start_local = day_start_local + timedelta(hours=hour)
            hour_end_local = day_start_local + timedelta(hours=hour + 1)
            overlap = max(
                0.0,
                min(clipped_end, hour_end_local.timestamp())
                - max(clipped_start, hour_start_local.timestamp()),
            )
            hourly_seconds[hour] += overlap

    return {
        "building_name": building_name,
        "date": selected_date.isoformat(),
        "timezone": timezone_name,
        "generated_at": timestamp,
        "summary": {
            "visits": total_visits,
            "occupied_seconds": int(round(total_seconds)),
            "rooms_with_presence": sum(
                room["occupied_seconds"] > 0
                for room in room_summaries.values()
            ),
        },
        "hourly": [
            {
                "hour": hour,
                "occupied_room_minutes": round(seconds / 60.0, 1),
            }
            for hour, seconds in enumerate(hourly_seconds)
        ],
        "rooms": list(room_summaries.values()),
        "sessions": sessions,
    }
