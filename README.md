# WiFi Sensing Lab

A connected collection of privacy-aware Wi-Fi CSI sensing projects for ESP32.

## Projects

| Project | Purpose | Status |
| --- | --- | --- |
| [ESP32 Wi-Fi Presence](https://github.com/Mr-Ashkan/esp32-wifi-presence) | Binary human presence detection with one ESP32 and a router | Firmware builds |
| [Motion TinyML](projects/motion-tinyml/) | On-device classification of still, walking, sitting-down, and intense motion | Included here |
| [Multi-room Network](projects/multi-room/) | One ESP32 per room with a local building dashboard and event history | Included here |

All projects use the same principles: local processing, reproducible ESP-IDF
builds, clear calibration steps, and no camera or microphone.

## Repository layout

```text
projects/
├── motion-tinyml/
│   ├── firmware/       ESP-IDF application
│   ├── training/       Capture, training, testing, and C export tools
│   └── README.md       Complete Persian guide
└── multi-room/
    ├── node-firmware/  Shared ESP32 room-node firmware
    ├── central/        Local server, SQLite, simulator, and dashboard
    ├── protocol/       HTTP/JSON API contract
    └── README.md       Complete Persian deployment guide
```

## Important limitation

Wi-Fi CSI classification is environment-dependent. A model trained in one
room is not expected to work reliably in another room. The included demo model
validates the software pipeline only; collect and train on local data before
using predictions.

## License

[MIT](LICENSE)
