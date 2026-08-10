**English** | [简体中文](README.zh-CN.md)

# M5 StopWatch Codex Pet

This project converts a Codex desktop pet spritesheet into RGB565 frames that can be displayed on an M5Stack StopWatch. It also provides a circular Codex status dashboard with pet animations, MODEL / EFFORT indicators, usage metrics, activity time, task summaries, battery level, and a clock.

## Features

- `src/main.cpp`: StopWatch firmware that reads pet frames from LittleFS and renders the dashboard UI.
- `data/pet/`: RGB565 frame assets and `manifest.json` uploaded to LittleFS.
- `scripts/convert_pet.py`: Converts a Codex pet `spritesheet.webp` into StopWatch frame assets.
- `scripts/sync_codex_usage.py`: Reads local Codex Usage data, `~/.codex/config.toml`, and `~/.codex/sessions`, then syncs them to the StopWatch over BLE, USB, or WiFi.
- `tests/`: Regression tests for the sync protocol, asset conversion, and firmware configuration.

## Prerequisites

You need Python 3, PlatformIO, and an M5Stack StopWatch. Create a virtual environment in the project root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

If the Codex Usage executable is not located next to the project, specify it explicitly:

```bash
export CODEX_USAGE_BINARY="/path/to/CodexUsageMenuBar"
```

If your system does not detect the serial port automatically, find the device port first. On macOS:

```bash
ls /dev/cu.* | grep -Ei 'usb|modem|serial'
```

You can then reuse it through an environment variable:

```bash
export STOPWATCH_PORT="/dev/cu.usbmodemXXXX"
```

## Generate Pet Assets

By default, the converter reads the Codex pet spritesheet from the current user's Codex pet directory:

```bash
.venv/bin/python scripts/convert_pet.py \
  --source ~/.codex/pets/xiaolan/spritesheet.webp \
  --output-dir data \
  --pet-id xiaolan
```

Generated files are written to `data/pet/`. The generated `manifest.json` records only the source filename and does not expose an absolute local path.

## Build and Flash

The default `default_16MB.csv` filesystem is not large enough for the complete pet assets. This project uses `partitions_16m_littlefs.csv` to reserve additional space for LittleFS.

```bash
.venv/bin/pio run
.venv/bin/pio run --target uploadfs --upload-port "$STOPWATCH_PORT"
.venv/bin/pio run --target upload --upload-port "$STOPWATCH_PORT"
```

Monitor serial output:

```bash
.venv/bin/pio device monitor --port "$STOPWATCH_PORT" --baud 115200
```

You can also capture a short startup log:

```bash
.venv/bin/python scripts/read_serial_once.py --port "$STOPWATCH_PORT"
```

## BLE Sync

BLE is the recommended sync method. The HTTP service listens only on `127.0.0.1` by default. Every 15 seconds, the browser page sends the local Codex status to the StopWatch through Web Bluetooth, so the StopWatch does not need a WiFi connection.

```bash
.venv/bin/python -u scripts/sync_codex_usage.py --serve-http --http-port 8765
```

Open:

```text
http://127.0.0.1:8765/ble
```

Click **连接并开始同步** (Connect and start syncing). The page sends the sync packet as short BLE writes and finishes with `CUX|commit=1`, allowing the device to apply the update atomically.

## USB Serial Sync

Run a one-time foreground check:

```bash
.venv/bin/python scripts/sync_codex_usage.py --once --stdout
.venv/bin/python scripts/sync_codex_usage.py --once --port "$STOPWATCH_PORT"
```

Run continuous sync:

```bash
.venv/bin/python -u scripts/sync_codex_usage.py --port "$STOPWATCH_PORT" --interval 15
```

## WiFi Sync

In WiFi mode, the StopWatch accesses the `/codex` endpoint directly from your computer. Enable LAN access only when you understand what the endpoint exposes:

```bash
.venv/bin/python -u scripts/sync_codex_usage.py \
  --serve-http \
  --host 0.0.0.0 \
  --http-port 8765
```

Then send the WiFi configuration to the StopWatch over USB:

```bash
.venv/bin/python scripts/sync_codex_usage.py \
  --send-wifi-config \
  --ssid "YOUR_WIFI_NAME" \
  --password "YOUR_WIFI_PASSWORD" \
  --url "http://YOUR_COMPUTER_LAN_IP:8765/codex" \
  --port "$STOPWATCH_PORT"
```

The device stores the SSID, password, and URL in NVS and reuses them after a restart. The firmware does not print the SSID or password to the serial log.

## Privacy and Security

- `/codex` returns the active model, reasoning effort, Codex Usage metrics, estimated activity time, recent task titles, and task summaries. It listens only on `127.0.0.1` by default. Do not use `--host 0.0.0.0` on an untrusted network.
- `scripts/sync_codex_usage.py` reads `~/.codex/config.toml`, `~/.codex/sessions`, `~/.codex/state_5.sqlite`, and `~/.codex/session_index.jsonl`. Packet fields are sanitized and length-limited before synchronization.
- WiFi credentials are stored in the device NVS. Erase the flash, or reflash the device and clear NVS, before transferring the device or using it in a public demonstration.
- `*.log`, local databases, virtual environments, and PlatformIO build artifacts are excluded by `.gitignore`. Do not commit local runtime logs.

## Validation

```bash
.venv/bin/python -m unittest discover -v
.venv/bin/pio run
```

If you do not have a virtual environment yet, you can run the unit tests with the system Python first:

```bash
python3 -m unittest discover -v
```

## Asset Licensing Notice

This repository contains `data/pet/*.rgb565` assets generated from a pet spritesheet. Before publishing or redistributing the repository, make sure that the original spritesheet and its derived assets are licensed for redistribution. Otherwise, remove `data/pet/` and require users to convert their own local assets.
