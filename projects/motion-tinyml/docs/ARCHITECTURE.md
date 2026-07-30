# Architecture

## Runtime path

```text
2.4 GHz router
      │ ping replies
      ▼
ESP32 Wi-Fi CSI
      │
      ▼
esp_wifi_sensing diagnostics
      │ jitter, wander, FSM state
      ▼
2-second feature window
      │ 10 statistical features
      ▼
standardization → 10×12 ReLU layer → 12×4 output layer
      │
      ▼
still / walking / sitting / intense + confidence
```

## Training path

```text
serial label command
      │
      ▼
ESP32 emits MLDATA windows
      │
      ▼
capture_serial.py → local CSV
      │
      ▼
train_model.py → validation metrics + model_data.h
      │
      ▼
rebuild and flash firmware
```

The runtime has no dependency on Python, NumPy, TensorFlow, or cloud services.
Only the training computer uses Python and NumPy.
