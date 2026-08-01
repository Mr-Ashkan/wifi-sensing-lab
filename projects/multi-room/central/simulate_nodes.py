#!/usr/bin/env python3
"""Send realistic demo telemetry without physical ESP32 boards."""

from __future__ import annotations

import argparse
import json
import os
import random
import time
import urllib.error
import urllib.request
import uuid

ROOMS = [
    ("living-room", "پذیرایی"),
    ("bedroom", "اتاق خواب"),
    ("office", "اتاق کار"),
]
MOTIONS = ("still", "active", "walking", "sitting", "intense")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8080/api/v1/telemetry",
    )
    parser.add_argument("--interval", type=float, default=2.0)
    return parser.parse_args()


def main() -> None:
    arguments = parse_arguments()
    api_key = os.environ.get("BUILDING_API_KEY", "")
    if not api_key:
        raise SystemExit("Set BUILDING_API_KEY before starting the simulator")

    boot_ids = {node: uuid.uuid4().hex[:16] for node, _ in ROOMS}
    sequences = {node: 0 for node, _ in ROOMS}
    occupied = {node: False for node, _ in ROOMS}
    started = time.monotonic()

    print(f"Sending {len(ROOMS)} simulated rooms to {arguments.url}")
    try:
        while True:
            for node_id, room_name in ROOMS:
                if random.random() < 0.12:
                    occupied[node_id] = not occupied[node_id]
                motion = (
                    random.choice(MOTIONS[1:])
                    if occupied[node_id] and random.random() < 0.45
                    else "still"
                )
                message = {
                    "node_id": node_id,
                    "room_name": room_name,
                    "boot_id": boot_ids[node_id],
                    "sequence": sequences[node_id],
                    "occupied": occupied[node_id],
                    "motion": motion,
                    "confidence": round(random.uniform(0.72, 0.98), 3),
                    "rssi": random.randint(-72, -40),
                    "uptime_ms": int((time.monotonic() - started) * 1000),
                    "firmware": "simulator-1.0",
                }
                request = urllib.request.Request(
                    arguments.url,
                    data=json.dumps(message).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-API-Key": api_key,
                    },
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(request, timeout=3) as response:
                        response.read()
                    sequences[node_id] += 1
                except urllib.error.URLError as error:
                    print(f"{node_id}: {error}")
            time.sleep(arguments.interval)
    except KeyboardInterrupt:
        print("\nSimulator stopped")


if __name__ == "__main__":
    main()
