[English](README.md) | **简体中文**

# M5 StopWatch Codex Pet

这个工程把 Codex 桌面宠物图集转换成 M5Stack StopWatch 可显示的 RGB565 帧，并在圆屏上显示 Codex 状态面板：宠物动画、MODEL / EFFORT、使用量、活动时间、任务摘要、电量和时钟。

## 功能

- `src/main.cpp`：StopWatch 固件，读取 LittleFS 中的宠物帧并绘制仪表 UI。
- `data/pet/`：上传到 LittleFS 的 RGB565 帧资源和 `manifest.json`。
- `scripts/convert_pet.py`：把 Codex 宠物 `spritesheet.webp` 转换为 StopWatch 帧资源。
- `scripts/sync_codex_usage.py`：读取本机 Codex Usage、`~/.codex/config.toml` 和 `~/.codex/sessions`，通过 BLE、USB 或 WiFi 同步到 StopWatch。
- `tests/`：同步协议、资源转换和固件配置回归测试。

## 环境准备

需要 Python 3、PlatformIO 和 M5Stack StopWatch。建议在项目根目录创建虚拟环境：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

如果 Codex Usage 可执行文件不在项目相邻目录，可以显式指定：

```bash
export CODEX_USAGE_BINARY="/path/to/CodexUsageMenuBar"
```

如果系统没有自动识别串口，先查询设备端口：

```bash
ls /dev/cu.* | grep -Ei 'usb|modem|serial'
```

之后可以通过环境变量复用：

```bash
export STOPWATCH_PORT="/dev/cu.usbmodemXXXX"
```

## 生成宠物资源

默认读取当前用户的 Codex 宠物图集：

```bash
.venv/bin/python scripts/convert_pet.py \
  --source ~/.codex/pets/xiaolan/spritesheet.webp \
  --output-dir data \
  --pet-id xiaolan
```

生成结果会写入 `data/pet/`。`manifest.json` 只记录源文件名，不记录本机绝对路径。

## 构建和烧录

默认 `default_16MB.csv` 的文件系统空间不够放完整宠物资源，本工程使用 `partitions_16m_littlefs.csv` 给 LittleFS 预留空间。

```bash
.venv/bin/pio run
.venv/bin/pio run --target uploadfs --upload-port "$STOPWATCH_PORT"
.venv/bin/pio run --target upload --upload-port "$STOPWATCH_PORT"
```

查看串口日志：

```bash
.venv/bin/pio device monitor --port "$STOPWATCH_PORT" --baud 115200
```

也可以短暂读取一次启动日志：

```bash
.venv/bin/python scripts/read_serial_once.py --port "$STOPWATCH_PORT"
```

## BLE 同步

推荐优先使用 BLE。默认 HTTP 服务只监听 `127.0.0.1`，浏览器页面每 15 秒把本机 Codex 状态通过 Web Bluetooth 写入 StopWatch，StopWatch 不需要连接 WiFi。

```bash
.venv/bin/python -u scripts/sync_codex_usage.py --serve-http --http-port 8765
```

打开：

```text
http://127.0.0.1:8765/ble
```

点击“连接并开始同步”。页面会把同步包拆成短 BLE 写入，最后发送 `CUX|commit=1` 让设备端原子提交。

## USB 串口同步

前台验证一次：

```bash
.venv/bin/python scripts/sync_codex_usage.py --once --stdout
.venv/bin/python scripts/sync_codex_usage.py --once --port "$STOPWATCH_PORT"
```

持续同步：

```bash
.venv/bin/python -u scripts/sync_codex_usage.py --port "$STOPWATCH_PORT" --interval 15
```

## WiFi 同步

WiFi 模式会让 StopWatch 直接访问电脑上的 `/codex` 接口。只有在你理解暴露范围时才建议启用局域网监听：

```bash
.venv/bin/python -u scripts/sync_codex_usage.py \
  --serve-http \
  --host 0.0.0.0 \
  --http-port 8765
```

然后通过 USB 写入 WiFi 配置：

```bash
.venv/bin/python scripts/sync_codex_usage.py \
  --send-wifi-config \
  --ssid "你的 WiFi 名称" \
  --password "你的 WiFi 密码" \
  --url "http://你的电脑局域网 IP:8765/codex" \
  --port "$STOPWATCH_PORT"
```

设备会把 SSID、密码和 URL 保存到 NVS，后续重启后继续使用。固件不会把 SSID 或密码打印到串口日志。

## 隐私和安全

- `/codex` 会返回当前模型、推理档位、Codex Usage 使用量、估算活动时间、最近任务标题和摘要。默认只监听 `127.0.0.1`，不要在不可信网络中使用 `--host 0.0.0.0`。
- `scripts/sync_codex_usage.py` 会读取 `~/.codex/config.toml`、`~/.codex/sessions`、`~/.codex/state_5.sqlite` 和 `~/.codex/session_index.jsonl`，但同步包会做长度裁剪和字段清洗。
- WiFi 配置会存储在设备 NVS 中。转让或公开演示设备前，建议擦除 flash 或重新烧录并清空 NVS。
- `*.log`、本地数据库、虚拟环境和 PlatformIO 构建产物已加入 `.gitignore`，不要提交本机运行日志。

## 验证

```bash
.venv/bin/python -m unittest discover -v
.venv/bin/pio run
```

如果没有虚拟环境，也可以先使用系统 Python 跑单元测试：

```bash
python3 -m unittest discover -v
```

## 授权注意

本仓库包含从宠物图集生成的 `data/pet/*.rgb565` 资源。公开发布前请确认原始宠物图集和派生资源具备可分发授权；如果没有，请移除 `data/pet/` 并让用户自行转换本地资源。
