#!/usr/bin/env python3
"""把本机 Codex Usage 状态同步到 StopWatch。"""

from __future__ import annotations

import argparse
import json
import os
import socket
import re
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


CODEX_USAGE_APP_RELATIVE_PATH = (
    Path("codex-usage-menubar")
    / "dist"
    / "Codex Usage.app"
    / "Contents"
    / "MacOS"
    / "CodexUsageMenuBar"
)


def default_codex_usage_binary() -> Path:
    env_path = os.environ.get("CODEX_USAGE_BINARY")
    if env_path:
        return Path(env_path).expanduser()

    current = Path(__file__).resolve()
    candidates = [
        current.parents[2] / CODEX_USAGE_APP_RELATIVE_PATH,
        current.parents[1] / CODEX_USAGE_APP_RELATIVE_PATH,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


DEFAULT_CODEX_USAGE_BINARY = default_codex_usage_binary()
DEFAULT_CONFIG = Path.home() / ".codex" / "config.toml"
DEFAULT_SESSIONS_ROOT = Path.home() / ".codex" / "sessions"
DEFAULT_STATE_DB = Path.home() / ".codex" / "state_5.sqlite"
DEFAULT_SESSION_INDEX = Path.home() / ".codex" / "session_index.jsonl"
DEFAULT_PORT = os.environ.get("STOPWATCH_PORT", "/dev/cu.usbmodem2101")
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8765
DEFAULT_SYNC_INTERVAL = 15.0
MAX_TASKS = 4
VISIBLE_TASK_CARDS = 2
TASK_MESSAGE_ACTIVE_SECONDS = 900
RECENT_SESSION_ACTIVE_SECONDS = 3600
BLE_SERVICE_UUID = "d8e8b15d-4f27-4b7a-91e0-0b9f6f2d8101"
BLE_CHARACTERISTIC_UUID = "d8e8b15d-4f27-4b7a-91e0-0b9f6f2d8102"
TIMESTAMP_RE = re.compile(r'"timestamp"\s*:\s*"([^"]+)"')
CONFIG_RE = re.compile(r"^([A-Za-z0-9_]+)\s*=\s*(.+?)\s*$")
WINDOW_RE = re.compile(r"^(\S+)\s+(\d{1,3})%\s+reset\s+(.+)$")
REQUEST_MARKER_RE = re.compile(r"(?:^|\n)#+\s*My request for Codex:\s*", re.IGNORECASE)
IMAGE_BLOCK_RE = re.compile(r"<image\b[^>]*>.*?</image>", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class CodexConfig:
    model: str
    effort: str
    mode: str


@dataclass(frozen=True)
class UsageSnapshot:
    primary_label: str
    primary_used_percent: int
    secondary_label: str
    secondary_used_percent: int


@dataclass(frozen=True)
class ActivitySnapshot:
    day_minutes: int
    week_minutes: int


@dataclass(frozen=True)
class TaskSnapshot:
    status: str
    title: str
    body: str
    age: str


def clamp_percent(value: int) -> int:
    return max(0, min(100, value))


def normalize_window_label(label: str) -> str:
    if label == "5小时":
        return "5H"
    if label == "1周":
        return "WEEK"
    if label.endswith("小时"):
        return f"{label[:-2]}H"
    if label.endswith("分钟"):
        return f"{label[:-2]}M"
    if label.endswith("周"):
        return f"{label[:-1]}WK"
    return label.upper()[:6]


def parse_codex_usage_once(text: str) -> UsageSnapshot:
    windows: list[tuple[str, int]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        match = WINDOW_RE.match(line)
        if match is None:
            continue
        remaining = clamp_percent(int(match.group(2)))
        windows.append((normalize_window_label(match.group(1)), 100 - remaining))

    primary = windows[0] if len(windows) >= 1 else ("5H", -1)
    secondary = windows[1] if len(windows) >= 2 else ("WEEK", -1)
    return UsageSnapshot(
        primary_label=primary[0],
        primary_used_percent=primary[1],
        secondary_label=secondary[0],
        secondary_used_percent=secondary[1],
    )


def read_string_config(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("["):
            continue
        match = CONFIG_RE.match(line)
        if match is None:
            continue
        key, raw_value = match.groups()
        value = raw_value.strip()
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        values[key] = value
    return values


def read_codex_config(path: Path = DEFAULT_CONFIG) -> CodexConfig:
    values = read_string_config(path)
    return CodexConfig(
        model=values.get("model", "--"),
        effort=values.get("model_reasoning_effort", "--").upper(),
        mode=values.get("service_tier") or values.get("model_mode") or "auto",
    )


def parse_timestamp(value: str) -> datetime | None:
    try:
        normalized = value.replace("Z", "+00:00")
        return datetime.fromisoformat(normalized).astimezone(timezone.utc)
    except ValueError:
        return None


def iter_session_timestamps(path: Path) -> list[datetime]:
    timestamps: list[datetime] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                match = TIMESTAMP_RE.search(line)
                if match is None:
                    continue
                timestamp = parse_timestamp(match.group(1))
                if timestamp is not None:
                    timestamps.append(timestamp)
    except OSError:
        return []
    return timestamps


def estimate_activity_minutes(
    sessions_root: Path = DEFAULT_SESSIONS_ROOT,
    *,
    now: datetime | None = None,
    days: int,
    max_idle_gap_seconds: int = 300,
) -> int:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = now - timedelta(days=days)
    timestamps: list[datetime] = []

    for offset in range(days + 1):
        current = now - timedelta(days=offset)
        day_dir = sessions_root / f"{current.year:04d}" / f"{current.month:02d}" / f"{current.day:02d}"
        if not day_dir.exists():
            continue
        for path in day_dir.glob("*.jsonl"):
            timestamps.extend(ts for ts in iter_session_timestamps(path) if cutoff <= ts <= now)

    if len(timestamps) < 2:
        return 0

    active_seconds = 0.0
    previous: datetime | None = None
    for timestamp in sorted(set(timestamps)):
        if previous is not None:
            gap = (timestamp - previous).total_seconds()
            if 0 < gap <= max_idle_gap_seconds:
                active_seconds += gap
        previous = timestamp
    return int(round(active_seconds / 60))


def percentage(value: int, baseline: int) -> int:
    if value < 0:
        return -1
    return clamp_percent(int(round(value * 100 / baseline)))


def sanitize(value: str, max_length: int) -> str:
    allowed = []
    for char in value:
        if char.isalnum() or char in ".-_+":
            allowed.append(char)
    result = "".join(allowed)
    return (result or "--")[:max_length]


def format_percent(value: int) -> str:
    return str(value) if value >= 0 else "-1"


def clock_datetime(now: datetime | None = None) -> datetime:
    return now or datetime.now().astimezone()


def format_clock(now: datetime | None = None) -> str:
    current = clock_datetime(now)
    weekdays = ["一", "二", "三", "四", "五", "六", "日"]
    weekday = weekdays[current.weekday()]
    return f"{current.month}月{current.day}日 周{weekday} {current:%H:%M:%S}"


def format_clock_timestamp(now: datetime | None = None) -> str:
    return str(int(clock_datetime(now).timestamp()))


def format_timezone_offset_minutes(now: datetime | None = None) -> str:
    offset = clock_datetime(now).utcoffset()
    if offset is None:
        return "0"
    return str(int(offset.total_seconds() // 60))


def clean_packet_value(value: str, max_length: int) -> str:
    return value.replace("|", "").replace("\r", "").replace("\n", "").strip()[:max_length]


def clean_packet_value_bytes(value: str, max_bytes: int) -> str:
    normalized = " ".join(value.replace("|", " ").replace("\r", " ").replace("\n", " ").split())
    encoded = normalized.encode("utf-8")[:max_bytes]
    return encoded.decode("utf-8", errors="ignore").strip()


def extract_codex_request_text(value: str) -> str:
    cleaned = IMAGE_BLOCK_RE.sub(" ", value.replace("\\n", "\n"))
    marker = None
    for match in REQUEST_MARKER_RE.finditer(cleaned):
        marker = match
    if marker is not None:
        cleaned = cleaned[marker.end() :]
    lines: list[str] = []
    skip_files_block = False
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if line == "# Files mentioned by the user:":
            skip_files_block = True
            continue
        if skip_files_block:
            if REQUEST_MARKER_RE.match(line):
                skip_files_block = False
            continue
        if line.startswith("## ") and ": /" in line:
            continue
        if line:
            lines.append(line.removeprefix("My request for Codex:").strip())
    return " ".join(line for line in lines if line)


def format_task_age(timestamp: datetime | None, *, now: datetime | None = None) -> str:
    if timestamp is None:
        return "--"
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    elapsed_seconds = max(0, int((current - timestamp.astimezone(timezone.utc)).total_seconds()))
    minutes = elapsed_seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    return f"{hours // 24}d"


def session_mtime(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def normalize_activity_timestamp(timestamp: datetime | None, *, now: datetime) -> datetime | None:
    if timestamp is None:
        return None
    activity = timestamp.astimezone(timezone.utc)
    return min(activity, now)


def iter_recent_session_paths(
    sessions_root: Path,
    *,
    now: datetime | None = None,
    days: int = 2,
) -> list[Path]:
    current = (now or datetime.now(timezone.utc)).astimezone()
    paths: list[Path] = []
    for offset in range(days):
        day = current - timedelta(days=offset)
        day_dir = sessions_root / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
        if day_dir.exists():
            paths.extend(day_dir.glob("*.jsonl"))
    return paths


def latest_session_path(sessions_root: Path, *, now: datetime | None = None) -> Path | None:
    paths = iter_recent_session_paths(sessions_root, now=now)
    if not paths:
        return None
    return max(paths, key=lambda path: path.stat().st_mtime)


def summarize_task_text(value: str, max_bytes: int) -> str:
    cleaned = clean_packet_value_bytes(extract_codex_request_text(value), max_bytes)
    return cleaned or "--"


def is_task_message_candidate(message: str) -> bool:
    stripped = message.strip()
    if not stripped:
        return False
    if stripped.startswith("The following is the Codex agent history added since your last approval assessment."):
        return False
    if stripped in {'{"outcome":"allow"}', '{"outcome": "allow"}'}:
        return False
    if '"user_authorization"' in stripped and '"outcome"' in stripped and '"risk_level"' in stripped:
        return False
    if "'user_authorization'" in stripped and "'outcome'" in stripped and "'risk_level'" in stripped:
        return False
    return True


def read_task_status_from_path(
    path: Path,
    *,
    now: datetime | None = None,
) -> TaskSnapshot:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    last_user = ""
    last_agent = ""
    last_timestamp: datetime | None = None
    try:
        with path.open("r", encoding="utf-8") as handle:
            for raw_line in handle:
                try:
                    item = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                payload = item.get("payload")
                if not isinstance(payload, dict) or item.get("type") != "event_msg":
                    continue
                message = payload.get("message")
                if not isinstance(message, str) or not message.strip():
                    continue
                if not is_task_message_candidate(message):
                    continue
                timestamp = parse_timestamp(str(item.get("timestamp", "")))
                if timestamp is not None:
                    last_timestamp = timestamp
                if payload.get("type") == "user_message":
                    last_user = message
                elif payload.get("type") == "agent_message":
                    last_agent = message
    except OSError:
        return TaskSnapshot("WAITING", "等待 Codex 任务", "session 文件暂时不可读", "--")

    message_activity = normalize_activity_timestamp(last_timestamp, now=current)
    file_activity = normalize_activity_timestamp(session_mtime(path), now=current)
    status = "IDLE"
    activity_timestamp = message_activity
    if message_activity is not None and (
        current - message_activity
    ).total_seconds() <= TASK_MESSAGE_ACTIVE_SECONDS:
        status = "RUNNING"
    elif file_activity is not None and (
        current - file_activity
    ).total_seconds() <= RECENT_SESSION_ACTIVE_SECONDS:
        status = "RUNNING"
        activity_timestamp = file_activity
    title = summarize_task_text(last_user or path.stem, 90)
    body = summarize_task_text(last_agent or "等待 Codex 输出状态", 150)
    return TaskSnapshot(status, title, body, format_task_age(activity_timestamp, now=current))


def read_session_index_titles(path: Path = DEFAULT_SESSION_INDEX) -> dict[str, str]:
    titles: dict[str, str] = {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            for raw_line in handle:
                try:
                    item = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                thread_id = item.get("id")
                title = item.get("thread_name")
                if isinstance(thread_id, str) and isinstance(title, str) and title.strip():
                    titles[thread_id] = title
    except OSError:
        return {}
    return titles


def read_thread_task_statuses(
    state_db: Path,
    session_index: Path = DEFAULT_SESSION_INDEX,
    *,
    now: datetime | None = None,
    limit: int = VISIBLE_TASK_CARDS,
) -> list[TaskSnapshot]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if not state_db.exists():
        return []
    cutoff = int((current - timedelta(seconds=RECENT_SESSION_ACTIVE_SECONDS)).timestamp())
    titles = read_session_index_titles(session_index)
    rows: list[tuple[str, str, str, str, int]] = []
    try:
        uri = f"file:{state_db}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as db:
            rows = db.execute(
                """
                select id, coalesce(rollout_path, ''), coalesce(title, ''),
                       coalesce(preview, ''), updated_at
                from threads
                where archived = 0
                  and source = 'vscode'
                  and updated_at >= ?
                order by updated_at desc, id desc
                limit ?
                """,
                (cutoff, limit),
            ).fetchall()
    except sqlite3.Error:
        return []

    tasks: list[TaskSnapshot] = []
    for thread_id, rollout_raw, title_raw, preview_raw, updated_at in rows:
        updated = datetime.fromtimestamp(int(updated_at), timezone.utc)
        rollout_path = Path(rollout_raw) if rollout_raw else None
        session_task = (
            read_task_status_from_path(rollout_path, now=current)
            if rollout_path is not None and rollout_path.exists()
            else None
        )
        title = summarize_task_text(titles.get(thread_id) or title_raw or preview_raw or thread_id, 90)
        body_source = session_task.body if session_task is not None else preview_raw
        body = summarize_task_text(body_source or "等待 Codex 输出状态", 150)
        tasks.append(TaskSnapshot("RUNNING", title, body, format_task_age(updated, now=current)))
    return tasks


def read_task_statuses(
    sessions_root: Path = DEFAULT_SESSIONS_ROOT,
    *,
    now: datetime | None = None,
    limit: int = VISIBLE_TASK_CARDS,
    state_db: Path | None = None,
    session_index: Path = DEFAULT_SESSION_INDEX,
) -> list[TaskSnapshot]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if state_db is not None:
        thread_tasks = read_thread_task_statuses(
            state_db,
            session_index,
            now=current,
            limit=limit,
        )
        if thread_tasks:
            return thread_tasks

    paths = sorted(
        iter_recent_session_paths(sessions_root, now=current),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    running_tasks: list[TaskSnapshot] = []
    fallback: TaskSnapshot | None = None
    for path in paths:
        task = read_task_status_from_path(path, now=current)
        if fallback is None:
            fallback = task
        if task.status == "RUNNING":
            running_tasks.append(task)
            if len(running_tasks) >= limit:
                break
    if running_tasks:
        return running_tasks
    if fallback is not None:
        return [fallback]
    return [TaskSnapshot("WAITING", "等待 Codex 任务", "没有读取到本机 session", "--")]


def read_task_status(
    sessions_root: Path = DEFAULT_SESSIONS_ROOT,
    *,
    now: datetime | None = None,
) -> TaskSnapshot:
    return read_task_statuses(sessions_root, now=now, limit=1)[0]


def build_packet(
    codex_config: CodexConfig,
    usage: UsageSnapshot,
    activity: ActivitySnapshot,
    tasks: TaskSnapshot | list[TaskSnapshot],
    *,
    now: datetime | None = None,
) -> str:
    clock_now = clock_datetime(now)
    day_percent = percentage(activity.day_minutes, 300)
    week_percent = percentage(activity.week_minutes, 1440)
    task_list = [tasks] if isinstance(tasks, TaskSnapshot) else list(tasks)
    if not task_list:
        task_list = [TaskSnapshot("WAITING", "等待 Codex 任务", "没有读取到本机 session", "--")]
    task_list = task_list[:MAX_TASKS]
    fields = [
        ("model", sanitize(codex_config.model, 16)),
        ("effort", sanitize(codex_config.effort, 6)),
        ("mode", sanitize(codex_config.mode, 10)),
        ("pLabel", sanitize(usage.primary_label, 6)),
        ("pUsed", format_percent(usage.primary_used_percent)),
        ("sLabel", sanitize(usage.secondary_label, 6)),
        ("sUsed", format_percent(usage.secondary_used_percent)),
        ("dayMin", str(max(0, activity.day_minutes))),
        ("weekMin", str(max(0, activity.week_minutes))),
        ("dayPct", format_percent(day_percent)),
        ("weekPct", format_percent(week_percent)),
        ("clock", clean_packet_value(format_clock(clock_now), 36)),
        ("clockTs", format_clock_timestamp(clock_now)),
        ("tzMin", format_timezone_offset_minutes(clock_now)),
        ("taskCount", str(len(task_list))),
    ]
    for index, task in enumerate(task_list):
        fields.extend(
            [
                (f"task{index}Status", sanitize(task.status, 12)),
                (f"task{index}Age", sanitize(task.age, 12)),
                (f"task{index}Title", clean_packet_value_bytes(task.title, 90)),
                (f"task{index}Body", clean_packet_value_bytes(task.body, 150)),
            ]
        )
    return "CUX|" + "|".join(f"{key}={value}" for key, value in fields) + "\n"


def clean_wifi_value(value: str) -> str:
    return value.replace("|", "").replace("\r", "").replace("\n", "").strip()


def build_wifi_config_packet(*, ssid: str, password: str, url: str) -> str:
    fields = [
        ("ssid", clean_wifi_value(ssid)),
        ("pass", clean_wifi_value(password)),
        ("url", clean_wifi_value(url)),
    ]
    return "WIFI|" + "|".join(f"{key}={value}" for key, value in fields) + "\n"


def ble_page_html() -> str:
    html = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Codex StopWatch BLE Sync</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #080b12; color: #f5f7ff; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif; }
    main { width: min(520px, calc(100vw - 48px)); }
    h1 { margin: 0 0 12px; font-size: 28px; letter-spacing: 0; }
    p { color: #aab4d0; line-height: 1.6; margin: 0 0 22px; }
    button { border: 0; border-radius: 8px; background: #5bb1ff; color: #05101f; font-size: 18px; font-weight: 700; padding: 13px 20px; cursor: pointer; }
    button.secondary { margin-left: 10px; background: #26304c; color: #d7ddf5; }
    pre { white-space: pre-wrap; margin-top: 22px; padding: 16px; border: 1px solid #26304c; border-radius: 8px; min-height: 72px; color: #9eeeff; background: #101622; }
  </style>
</head>
<body>
  <main>
    <h1>Codex StopWatch</h1>
    <p>通过浏览器蓝牙每 15 秒把本机 Codex Usage 写入 StopWatch，不需要 StopWatch 连接公司 WiFi。</p>
    <button id="connect">连接并开始同步</button>
    <button id="disconnect" class="secondary">断开</button>
    <pre id="status">等待连接...</pre>
  </main>
  <script>
    const SERVICE_UUID = "__BLE_SERVICE_UUID__";
    const CHARACTERISTIC_UUID = "__BLE_CHARACTERISTIC_UUID__";
    const BLE_CHUNK_BYTES = 16;
    const WRITE_DELAY_MS = 80;
    let device = null;
    let characteristic = null;
    let timerId = null;
    let reconnectTimerId = null;
    let syncing = false;

    function setStatus(text) {
      document.getElementById("status").textContent = text;
    }

    function sleep(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms));
    }

    async function writeChunk(chunk) {
      if (characteristic.properties.write && characteristic.writeValueWithResponse) {
        await characteristic.writeValueWithResponse(chunk);
        return;
      }
      if (characteristic.properties.writeWithoutResponse && characteristic.writeValueWithoutResponse) {
        await characteristic.writeValueWithoutResponse(chunk);
        return;
      }
      await characteristic.writeValue(chunk);
    }

    async function writeLine(line) {
      const body = line.endsWith("\\n") ? line : `${line}\\n`;
      const bytes = new TextEncoder().encode(body);
      for (let offset = 0; offset < bytes.length; offset += BLE_CHUNK_BYTES) {
        const chunk = bytes.slice(offset, offset + BLE_CHUNK_BYTES);
        await writeChunk(chunk);
        await sleep(WRITE_DELAY_MS);
      }
    }

    async function writePacket(packet) {
      await writeLine(packet);
    }

    async function syncOnce() {
      if (!characteristic) {
        return;
      }
      if (syncing) {
        return;
      }
      syncing = true;
      try {
        const response = await fetch("/codex", { cache: "no-store" });
        const packet = await response.text();
        await writePacket(packet);
        setStatus(`${packet.trim()}\nlast sync: ${new Date().toLocaleTimeString()}`);
      } catch (error) {
        setStatus(`BLE sync failed: ${error}`);
      } finally {
        syncing = false;
      }
    }

    function stopSyncTimer() {
      if (timerId) {
        clearInterval(timerId);
        timerId = null;
      }
    }

    function scheduleReconnect() {
      stopSyncTimer();
      characteristic = null;
      syncing = false;
      if (reconnectTimerId) {
        clearTimeout(reconnectTimerId);
      }
      reconnectTimerId = setTimeout(autoConnectAllowedDevice, 2500);
    }

    async function connectDevice(selectedDevice, source) {
      device = selectedDevice;
      device.removeEventListener("gattserverdisconnected", scheduleReconnect);
      device.addEventListener("gattserverdisconnected", scheduleReconnect);
      setStatus(`${source}: connecting ${device.name || "Codex StopWatch"}...`);
      const server = await device.gatt.connect();
      const service = await server.getPrimaryService(SERVICE_UUID);
      characteristic = await service.getCharacteristic(CHARACTERISTIC_UUID);
      await syncOnce();
      stopSyncTimer();
      timerId = setInterval(syncOnce, 15000);
    }

    async function autoConnectAllowedDevice() {
      if (!navigator.bluetooth.getDevices) {
        return;
      }
      try {
        const devices = await navigator.bluetooth.getDevices();
        const remembered = devices.find((candidate) =>
          candidate.name && candidate.name.startsWith("Codex StopWatch")
        );
        if (remembered) {
          await connectDevice(remembered, "auto");
        }
      } catch (error) {
        setStatus(`BLE auto reconnect failed: ${error}`);
      }
    }

    async function requestAndConnectDevice() {
      try {
        const selectedDevice = await navigator.bluetooth.requestDevice({
          filters: [{ namePrefix: "Codex StopWatch" }],
          optionalServices: [SERVICE_UUID],
        });
        await connectDevice(selectedDevice, "manual");
      } catch (error) {
        setStatus(`BLE sync failed: ${error}`);
      }
    }

    function disconnectDevice() {
      stopSyncTimer();
      if (reconnectTimerId) {
        clearTimeout(reconnectTimerId);
        reconnectTimerId = null;
      }
      if (device && device.gatt && device.gatt.connected) {
        device.gatt.disconnect();
      }
      characteristic = null;
      syncing = false;
      setStatus("已断开。再次点击连接按钮可以恢复同步。");
    }

    document.getElementById("connect").addEventListener("click", requestAndConnectDevice);
    document.getElementById("disconnect").addEventListener("click", disconnectDevice);
    window.addEventListener("load", autoConnectAllowedDevice);
  </script>
</body>
</html>
"""
    return (
        html.replace("__BLE_SERVICE_UUID__", BLE_SERVICE_UUID)
        .replace("__BLE_CHARACTERISTIC_UUID__", BLE_CHARACTERISTIC_UUID)
    )


def fetch_usage(codex_usage_binary: Path, timeout: float) -> UsageSnapshot:
    completed = subprocess.run(
        [str(codex_usage_binary), "--once"],
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return parse_codex_usage_once(completed.stdout)


def read_activity(sessions_root: Path) -> ActivitySnapshot:
    return ActivitySnapshot(
        day_minutes=estimate_activity_minutes(sessions_root, days=1),
        week_minutes=estimate_activity_minutes(sessions_root, days=7),
    )


def collect_packet(args: argparse.Namespace) -> str:
    codex_config = read_codex_config(args.config)
    try:
        usage = fetch_usage(args.codex_usage_binary, args.timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Codex Usage 读取失败：{exc}", file=sys.stderr)
        usage = UsageSnapshot("5H", -1, "WEEK", -1)
    activity = read_activity(args.sessions_root)
    tasks = read_task_statuses(
        args.sessions_root,
        state_db=args.state_db,
        session_index=args.session_index,
    )
    return build_packet(codex_config, usage, activity, tasks)


def run_stdout(args: argparse.Namespace) -> None:
    while True:
        sys.stdout.write(collect_packet(args))
        sys.stdout.flush()
        if args.once:
            return
        time.sleep(args.interval)


def run_serial(args: argparse.Namespace) -> None:
    try:
        import serial
    except ImportError as exc:
        raise SystemExit("缺少 pyserial，请先在项目虚拟环境中运行该脚本。") from exc

    with serial.Serial(args.port, args.baud, timeout=1) as device:
        time.sleep(args.reset_delay)
        while True:
            packet = collect_packet(args)
            device.write(packet.encode("utf-8"))
            device.flush()
            print(packet.strip(), flush=True)
            if args.once:
                return
            time.sleep(args.interval)


def guess_lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def run_http_server(args: argparse.Namespace) -> None:
    class CodexUsageHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib callback name
            path = self.path.split("?", 1)[0]
            if path == "/codex":
                packet = collect_packet(args).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(packet)))
                self.end_headers()
                self.wfile.write(packet)
                return
            if path == "/ble":
                content = ble_page_html().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            if path == "/":
                content = (
                    "<!doctype html><meta charset='utf-8'>"
                    "<title>Codex StopWatch</title>"
                    "<a href='/ble'>BLE sync</a><br><a href='/codex'>Codex packet</a>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            else:
                self.send_error(404)
                return

        def log_message(self, format: str, *args: object) -> None:
            print(f"{self.address_string()} - {format % args}", file=sys.stderr)

    server = HTTPServer((args.host, args.http_port), CodexUsageHandler)
    display_host = guess_lan_ip() if args.host in {"", "0.0.0.0"} else args.host
    print(
        f"Codex Usage HTTP server: http://{display_host}:{args.http_port}/codex "
        f"BLE: http://127.0.0.1:{args.http_port}/ble",
        flush=True,
    )
    server.serve_forever()


def send_wifi_config(args: argparse.Namespace) -> None:
    try:
        import serial
    except ImportError as exc:
        raise SystemExit("缺少 pyserial，请先在项目虚拟环境中运行该脚本。") from exc

    if not args.ssid:
        raise SystemExit("--send-wifi-config 需要提供 --ssid")
    url = args.url or f"http://{guess_lan_ip()}:{args.http_port}/codex"
    packet = build_wifi_config_packet(ssid=args.ssid, password=args.password or "", url=url)
    with serial.Serial(args.port, args.baud, timeout=1) as device:
        time.sleep(args.reset_delay)
        device.write(packet.encode("utf-8"))
        device.flush()
    print(packet.strip(), flush=True)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=DEFAULT_PORT)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--interval", type=float, default=DEFAULT_SYNC_INTERVAL)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--reset-delay", type=float, default=2.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--stdout", action="store_true", help="只打印同步包，不打开串口。")
    parser.add_argument("--serve-http", action="store_true", help="启动 WiFi 模式使用的 HTTP 数据服务。")
    parser.add_argument("--host", default=DEFAULT_HTTP_HOST)
    parser.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT)
    parser.add_argument("--send-wifi-config", action="store_true", help="通过 USB 串口把 WiFi 配置写入 StopWatch。")
    parser.add_argument("--ssid", default="")
    parser.add_argument("--password", default="")
    parser.add_argument("--url", default="")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--sessions-root", type=Path, default=DEFAULT_SESSIONS_ROOT)
    parser.add_argument("--state-db", type=Path, default=DEFAULT_STATE_DB)
    parser.add_argument("--session-index", type=Path, default=DEFAULT_SESSION_INDEX)
    parser.add_argument("--codex-usage-binary", type=Path, default=DEFAULT_CODEX_USAGE_BINARY)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv or sys.argv[1:])
    if args.send_wifi_config:
        send_wifi_config(args)
    elif args.serve_http:
        run_http_server(args)
    elif args.stdout:
        run_stdout(args)
    else:
        run_serial(args)


if __name__ == "__main__":
    main()
