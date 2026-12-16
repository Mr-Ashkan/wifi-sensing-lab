"""Run a repeatable, in-memory dashboard on loopback with synthetic rooms."""

from __future__ import annotations

import argparse
import json
import secrets
import threading
import time
from http.server import ThreadingHTTPServer

from server import ServerSettings, TelemetryStore, make_handler

# Alternate the occupied room every six seconds. No device or Wi-Fi data.
ROOMS = (("living-room", "پذیرایی"), ("bedroom", "اتاق خواب"), ("office", "اتاق کار"))
BUILDING = "نمونهٔ شبیه‌سازی‌شده"
INTERVAL = 2
OFFLINE = 10


def tick(store: TelemetryStore, sequence: int, now: float) -> None:
    for position, (node, title) in enumerate(ROOMS):
        active = (sequence // 3) % len(ROOMS) == position
        store.ingest(
            {
                "node_id": node,
                "room_name": title,
                "boot_id": "demo",
                "sequence": sequence,
                "occupied": active,
                "motion": "walking" if active else "still",
                "confidence": 0.9,
                "rssi": -48 - 4 * position,
                "uptime_ms": sequence * INTERVAL * 1000,
                "firmware": "demo",
            },
            now=now,
            offline_after=OFFLINE,
        )


def seed(store: TelemetryStore, now: float) -> int:
    for sequence in range(10):
        tick(store, sequence, now - (9 - sequence) * INTERVAL)
    return 10


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--once", action="store_true", help="Print one summary and exit")
    args = parser.parse_args()
    store = TelemetryStore()
    try:
        sequence = seed(store, time.time())
        if args.once:
            result = store.snapshot(building_name=BUILDING, offline_after=OFFLINE)
            print(json.dumps(result["summary"], sort_keys=True))
            return

        settings = ServerSettings(secrets.token_hex(24), BUILDING, OFFLINE, "Asia/Tehran")
        stop = threading.Event()

        def feed() -> None:
            current = sequence
            while not stop.wait(INTERVAL):
                tick(store, current, time.time())
                current += 1

        with ThreadingHTTPServer(
            ("127.0.0.1", args.port), make_handler(store, settings)
        ) as server:
            worker = threading.Thread(target=feed, daemon=True)
            worker.start()
            try:
                print(f"Synthetic rooms: http://127.0.0.1:{server.server_port} (Ctrl+C to stop)")
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                stop.set()
                worker.join()
    finally:
        store.close()


if __name__ == "__main__":
    main()
