# WiFi Sensing Lab

[![Build and tests](https://github.com/Mr-Ashkan/wifi-sensing-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Mr-Ashkan/wifi-sensing-lab/actions/workflows/ci.yml)

A connected collection of privacy-aware Wi-Fi CSI sensing projects for ESP32.

## Try the dashboard without hardware

From the repository root, use Python 3.11+ with no additional packages:

```sh
python projects/multi-room/central/demo.py
```

Open [127.0.0.1:8080](http://127.0.0.1:8080). Three synthetic rooms rotate
through occupied and clear states every six seconds. The demo uses the real
dashboard and history code with an in-memory database, listens only on
loopback, and needs no Wi-Fi credentials. Stop with Ctrl+C. Use `--port 8081`
if the port is taken, or `--once` to print the initial summary without a server.

```json
{"clear": 2, "occupied": 1, "offline": 0, "online": 3, "state": "occupied", "total": 3}
```

For a real deployment, follow the [Persian setup guide](projects/multi-room/README.md).

## Projects

| Project | Purpose | Status |
| --- | --- | --- |
| [ESP32 Wi-Fi Presence](https://github.com/Mr-Ashkan/esp32-wifi-presence) | Binary human presence detection with one ESP32 and a router | Firmware builds |
| [Motion TinyML](projects/motion-tinyml/) | On-device classification of still, walking, sitting-down, and intense motion | Training and C export tested with synthetic data |
| [Multi-room Network](projects/multi-room/) | One ESP32 per room with a local building dashboard and event history | Local demo, API tests and container checks |
| [Respiration Experiment](projects/respiration-experiment/) | Non-medical, environment-dependent breathing rhythm estimate for a still person | Experimental |

All projects use the same principles: local processing, reproducible ESP-IDF
builds, clear calibration steps, and no camera or microphone.

## Repository layout

```text
projects/
|-- motion-tinyml/
|   |-- firmware/       ESP-IDF application
|   |-- training/       Capture, training, testing, and C export tools
|   `-- README.md       Complete Persian guide
|-- multi-room/
|   |-- node-firmware/  Shared ESP32 room-node firmware
|   |-- central/        Local server, SQLite, simulator, and dashboard
|   |-- protocol/       HTTP/JSON API contract
|   `-- README.md       Complete Persian deployment guide
`-- respiration-experiment/
    |-- firmware/       Raw CSI capture and on-device spectral estimator
    |-- analysis/       Reference algorithm and deterministic tests
    `-- README.md       Flashing, setup, safety, and experiment guide
```

## Prebuilt firmware

Semantic tags automatically build single-file ESP32 images and publish them on
the [Releases page](https://github.com/Mr-Ashkan/wifi-sensing-lab/releases).
Users can flash a `*-complete.bin` at address `0x0` without compiling ESP-IDF.
See [the release documentation](docs/FIRMWARE_RELEASES.md) for asset contents,
checksums, and the publishing workflow.

## Important limitations

Wi-Fi CSI classification is environment-dependent. A model trained in one
room is not expected to work reliably in another room. The included demo model
validates the software pipeline only; collect and train on local data before
using predictions.

The respiration experiment is not a medical device and must never be used to
detect apnea, monitor a patient, trigger an emergency alarm, or make a health
decision. Lack of a valid estimate does not mean lack of breathing.

Use Wi-Fi sensing only with the knowledge and consent of people in the area.

## License

[MIT](LICENSE)
