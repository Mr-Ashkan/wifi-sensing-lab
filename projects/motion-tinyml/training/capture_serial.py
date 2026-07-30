"""Capture labelled MLDATA feature windows from the ESP32 serial port."""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import serial

from generate_demo_data import CLASS_NAMES, FEATURE_NAMES


def wait_until_ready(
    connection: serial.Serial,
    startup_timeout: float,
) -> None:
    print("Waiting for the first MLPRED line from the ESP32...")
    deadline = time.monotonic() + startup_timeout
    while time.monotonic() < deadline:
        line = connection.readline().decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith("MLPRED,"):
            print("Firmware is ready.")
            return
        if line.startswith(("MLERROR,", "MLSTATUS,")):
            print(line)
    raise TimeoutError(
        "No MLPRED line received. Check the port, Wi-Fi settings, and "
        "whether empty-room calibration has completed."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Capture labelled TinyML feature windows from an ESP32."
    )
    parser.add_argument("--port", required=True, help="For example COM5")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--label", choices=CLASS_NAMES, required=True)
    parser.add_argument("--seconds", type=float, default=180.0)
    parser.add_argument("--prepare-seconds", type=int, default=5)
    parser.add_argument("--startup-timeout", type=float, default=180.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not args.output.exists() or args.output.stat().st_size == 0

    with serial.Serial(
        args.port,
        args.baud,
        timeout=1.0,
        write_timeout=2.0,
    ) as connection, args.output.open(
        "a", newline="", encoding="utf-8"
    ) as output_file:
        writer = csv.writer(output_file)
        if needs_header:
            writer.writerow(("label", *FEATURE_NAMES))

        wait_until_ready(connection, args.startup_timeout)
        for remaining in range(args.prepare_seconds, 0, -1):
            print(f"Prepare for {args.label}: {remaining}")
            time.sleep(1)

        connection.write(f"label {args.label}\n".encode("ascii"))
        connection.flush()
        started = time.monotonic()
        captured = 0

        try:
            while time.monotonic() - started < args.seconds:
                line = (
                    connection.readline()
                    .decode("utf-8", errors="replace")
                    .strip()
                )
                if not line.startswith("MLDATA,"):
                    continue

                fields = line.split(",")
                if len(fields) != len(FEATURE_NAMES) + 2:
                    continue
                if fields[1] != args.label:
                    continue

                try:
                    values = [float(value) for value in fields[2:]]
                except ValueError:
                    continue

                writer.writerow((args.label, *(f"{value:.7f}" for value in values)))
                output_file.flush()
                captured += 1
                if captured % 10 == 0:
                    elapsed = time.monotonic() - started
                    print(
                        f"Captured {captured} windows "
                        f"({elapsed:.0f}/{args.seconds:.0f} s)"
                    )
        finally:
            connection.write(b"label off\n")
            connection.flush()

    print(f"Saved {captured} windows for {args.label} to {args.output}")
    if captured == 0:
        raise SystemExit("No MLDATA rows were captured")


if __name__ == "__main__":
    main()
