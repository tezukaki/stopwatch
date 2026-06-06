#!/usr/bin/env python3
"""短暂读取串口输出，用于验证 StopWatch 固件启动日志。"""

from __future__ import annotations

import argparse
import os
import time

import serial


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("STOPWATCH_PORT", "/dev/cu.usbmodem2101"))
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--seconds", type=float, default=6.0)
    parser.add_argument("--dtr", choices=("true", "false"), default="true")
    parser.add_argument("--rts", choices=("true", "false"), default="false")
    args = parser.parse_args()

    chunks: list[bytes] = []
    with serial.Serial(args.port, args.baud, timeout=0.2) as conn:
        conn.dtr = args.dtr == "true"
        conn.rts = args.rts == "true"
        deadline = time.time() + args.seconds
        time.sleep(0.5)
        while time.time() < deadline:
            data = conn.read(4096)
            if data:
                chunks.append(data)

    print(b"".join(chunks).decode("utf-8", "replace"))


if __name__ == "__main__":
    main()
