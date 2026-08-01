"""Show readable, non-medical respiration estimates from ESP32 serial output."""

from __future__ import annotations

import argparse
import json

import serial


STATUS_LABELS = {
    "warming_up": "در حال جمع‌آوری داده",
    "low_coverage": "بسته‌های CSI ناکافی",
    "no_signal": "ریتم قابل‌اندازه‌گیری نیست",
    "motion": "حرکت زیاد؛ ثابت بمانید",
    "low_confidence": "اطمینان پایین",
    "valid": "برآورد آزمایشی",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor RESP JSON serial lines")
    parser.add_argument("--port", required=True, help="Serial port, for example COM5")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    print("خروجی غیرپزشکی است و نباید برای تشخیص یا هشدار استفاده شود.")
    with serial.Serial(args.port, args.baud, timeout=1.0) as port:
        port.dtr = False
        port.rts = False
        while True:
            line = port.readline().decode("utf-8", errors="replace").strip()
            if not line.startswith("RESP,"):
                continue
            try:
                payload = json.loads(line.split(",", 1)[1])
            except (ValueError, json.JSONDecodeError):
                continue
            status = payload.get("status", "unknown")
            label = STATUS_LABELS.get(status, status)
            if status == "valid":
                print(
                    f"{label}: {payload['bpm']:.0f} تنفس/دقیقه | "
                    f"اطمینان {payload['confidence'] * 100:.0f}% | "
                    f"پوشش {payload['coverage'] * 100:.0f}%"
                )
            else:
                print(
                    f"{label} | اطمینان {payload.get('confidence', 0) * 100:.0f}% | "
                    f"حرکت {payload.get('motion', 0):.2f}"
                )


if __name__ == "__main__":
    main()
