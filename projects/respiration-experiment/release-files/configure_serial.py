"""Configure first-boot Wi-Fi credentials without recompiling firmware."""

from __future__ import annotations

import argparse
from getpass import getpass
import time

import serial


def wait_for(port: serial.Serial, token: bytes, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    received = bytearray()
    while time.monotonic() < deadline:
        chunk = port.read(port.in_waiting or 1)
        if chunk:
            received.extend(chunk)
            print(chunk.decode("utf-8", errors="replace"), end="", flush=True)
            if token in received:
                return
            if len(received) > 4096:
                del received[:-2048]
    raise TimeoutError(
        f"ESP32 did not print {token.decode(errors='replace')!r}. "
        "Press RESET and try again; for an already configured board, send "
        "the wifi-clear command first."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Configure Wi-Fi for the respiration experiment over UART"
    )
    parser.add_argument("--port", required=True, help="Serial port, for example COM5")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Ask a running firmware to erase saved credentials first",
    )
    args = parser.parse_args()

    ssid = input("2.4 GHz Wi-Fi SSID: ").strip()
    if not ssid:
        raise SystemExit("SSID cannot be empty")
    password = getpass("Wi-Fi password (empty for an open network): ")

    with serial.Serial(args.port, args.baud, timeout=0.25) as port:
        port.dtr = False
        port.rts = False
        if args.clear:
            port.write(b"wifi-clear\n")
            port.flush()
            time.sleep(1.0)

        wait_for(port, b"SSID> ", args.timeout)
        port.write(ssid.encode("utf-8") + b"\n")
        port.flush()
        wait_for(port, b"PASSWORD> ", 10.0)
        port.write(password.encode("utf-8") + b"\n")
        port.flush()
        wait_for(port, b"WIFI_SETUP_SAVED", 10.0)
        print("\nConfiguration saved. The ESP32 is connecting to Wi-Fi.")


if __name__ == "__main__":
    main()
