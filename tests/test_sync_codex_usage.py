import tempfile
import unittest
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import sync_codex_usage


class SyncCodexUsageTests(unittest.TestCase):
    def test_parse_codex_usage_once_converts_remaining_to_used(self) -> None:
        text = "\n".join(
            [
                "Codex 79%",
                "5小时 79% reset 14:23",
                "1周 67% reset 6月1日 10:33",
            ]
        )

        snapshot = sync_codex_usage.parse_codex_usage_once(text)

        self.assertEqual(snapshot.primary_label, "5H")
        self.assertEqual(snapshot.primary_used_percent, 21)
        self.assertEqual(snapshot.secondary_label, "WEEK")
        self.assertEqual(snapshot.secondary_used_percent, 33)

    def test_read_codex_config_extracts_model_effort_and_tier(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            config = Path(temp_raw) / "config.toml"
            config.write_text(
                'model = "gpt-5.5"\n'
                'model_reasoning_effort = "xhigh"\n'
                'service_tier = "fast"\n',
                encoding="utf-8",
            )

            codex_config = sync_codex_usage.read_codex_config(config)

            self.assertEqual(codex_config.model, "gpt-5.5")
            self.assertEqual(codex_config.effort, "XHIGH")
            self.assertEqual(codex_config.mode, "fast")

    def test_default_codex_usage_binary_can_be_overridden_for_moved_project(self) -> None:
        with patch.dict("os.environ", {"CODEX_USAGE_BINARY": "/tmp/CodexUsageMenuBar"}):
            self.assertEqual(
                sync_codex_usage.default_codex_usage_binary(),
                Path("/tmp/CodexUsageMenuBar"),
            )

    def test_sync_script_does_not_embed_personal_paths(self) -> None:
        source = Path("scripts/sync_codex_usage.py").read_text(encoding="utf-8")

        self.assertNotIn("/Users/lichunsheng", source)

    def test_build_packet_uses_compact_key_value_protocol(self) -> None:
        packet = sync_codex_usage.build_packet(
            sync_codex_usage.CodexConfig(model="gpt-5.5", effort="XHIGH", mode="fast"),
            sync_codex_usage.UsageSnapshot(
                primary_label="5H",
                primary_used_percent=21,
                secondary_label="WEEK",
                secondary_used_percent=33,
            ),
            sync_codex_usage.ActivitySnapshot(day_minutes=49, week_minutes=78),
            [
                sync_codex_usage.TaskSnapshot(
                    status="RUNNING",
                    title="调整MODEL与底部信息布局",
                    body="正在烧录并验证 StopWatch 固件",
                    age="1m",
                )
            ],
            now=datetime(2026, 5, 29, 15, 29, 48, tzinfo=timezone.utc),
        )

        self.assertEqual(
            packet,
            "CUX|model=gpt-5.5|effort=XHIGH|mode=fast|pLabel=5H|pUsed=21|sLabel=WEEK|"
            "sUsed=33|dayMin=49|weekMin=78|dayPct=16|weekPct=5|clock=5月29日 周五 15:29:48|"
            "clockTs=1780068588|tzMin=0|taskCount=1|task0Status=RUNNING|task0Age=1m|"
            "task0Title=调整MODEL与底部信息布局|task0Body=正在烧录并验证 StopWatch 固件\n",
        )

    def test_build_packet_includes_multiple_running_tasks(self) -> None:
        packet = sync_codex_usage.build_packet(
            sync_codex_usage.CodexConfig(model="gpt-5.5", effort="XHIGH", mode="fast"),
            sync_codex_usage.UsageSnapshot("5H", 21, "WEEK", 33),
            sync_codex_usage.ActivitySnapshot(day_minutes=49, week_minutes=78),
            [
                sync_codex_usage.TaskSnapshot("RUNNING", "任务一", "状态一", "1m"),
                sync_codex_usage.TaskSnapshot("RUNNING", "任务二", "状态二", "2m"),
            ],
            now=datetime(2026, 5, 29, 15, 29, 48, tzinfo=timezone.utc),
        )

        self.assertIn("taskCount=2", packet)
        self.assertIn("task0Title=任务一", packet)
        self.assertIn("task1Title=任务二", packet)
        self.assertIn("task1Body=状态二", packet)

    def test_format_clock_uses_reference_style(self) -> None:
        clock = sync_codex_usage.format_clock(
            datetime(2026, 5, 29, 15, 29, 48, tzinfo=timezone.utc)
        )

        self.assertEqual(clock, "5月29日 周五 15:29:48")

    def test_clock_timestamp_and_timezone_are_encoded_for_device_tick(self) -> None:
        fixed = datetime(2026, 5, 29, 15, 29, 48, tzinfo=timezone.utc)

        self.assertEqual(sync_codex_usage.format_clock_timestamp(fixed), "1780068588")
        self.assertEqual(sync_codex_usage.format_timezone_offset_minutes(fixed), "0")

    def test_build_wifi_config_packet_uses_same_key_value_style(self) -> None:
        packet = sync_codex_usage.build_wifi_config_packet(
            ssid="Office WiFi",
            password="example-password",
            url="http://192.168.1.2:8765/codex",
        )

        self.assertEqual(
            packet,
            "WIFI|ssid=Office WiFi|pass=example-password|url=http://192.168.1.2:8765/codex\n",
        )

    def test_default_refresh_interval_is_fifteen_seconds(self) -> None:
        args = sync_codex_usage.parse_args(["--stdout", "--once"])

        self.assertEqual(args.interval, 15.0)
        self.assertEqual(args.host, "127.0.0.1")

    def test_read_task_status_from_latest_codex_session(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            older = day_dir / "rollout-old.jsonl"
            latest = day_dir / "rollout-latest.jsonl"
            older.write_text(
                '{"timestamp":"2026-05-29T08:00:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"旧任务"}}\n',
                encoding="utf-8",
            )
            latest.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                        '"payload":{"type":"user_message","message":"按照方案A来做，第二个页面需要能展示正在运行任务的状态"}}',
                        '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"正在实现滑屏和任务状态页。"}}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            os.utime(older, (1, 1))
            os.utime(latest, (2, 2))

            task = sync_codex_usage.read_task_status(
                root,
                now=datetime(2026, 5, 29, 9, 1, 20, tzinfo=timezone.utc),
            )

            self.assertEqual(task.status, "RUNNING")
            self.assertEqual(task.age, "0m")
            self.assertEqual(task.title, "按照方案A来做，第二个页面需要能展示正在运行任务的状态")
            self.assertEqual(task.body, "正在实现滑屏和任务状态页。")

    def test_read_task_status_strips_file_reference_block_from_user_message(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            session = day_dir / "rollout-latest.jsonl"
            user_message = (
                "# Files mentioned by the user:\\n\\n"
                "## ac451afa.mov: /tmp/ac451afa.mov\\n\\n"
                "## My request for Codex:\\n"
                "有几个问题：\\n"
                "1、任务顶部出现的长串为什么会出现？\\n"
                "<image name=[Image #1]>ignored</image>"
            )
            session.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                        f'"payload":{{"type":"user_message","message":"{user_message}"}}}}',
                        '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"正在处理任务页标题。"}}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            task = sync_codex_usage.read_task_status(
                root,
                now=datetime(2026, 5, 29, 9, 1, 20, tzinfo=timezone.utc),
            )

            self.assertTrue(task.title.startswith("有几个问题"))
            self.assertNotIn("Files mentioned", task.title)
            self.assertNotIn("ac451afa", task.title)

    def test_read_task_statuses_returns_multiple_running_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            first = day_dir / "rollout-first.jsonl"
            second = day_dir / "rollout-second.jsonl"
            first.write_text(
                '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"第一个运行任务"}}\n'
                '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                '"payload":{"type":"agent_message","message":"第一个任务状态"}}\n',
                encoding="utf-8",
            )
            second.write_text(
                '{"timestamp":"2026-05-29T09:01:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"第二个运行任务"}}\n'
                '{"timestamp":"2026-05-29T09:01:30.000Z","type":"event_msg",'
                '"payload":{"type":"agent_message","message":"第二个任务状态"}}\n',
                encoding="utf-8",
            )
            os.utime(first, (1, 1))
            os.utime(second, (2, 2))

            tasks = sync_codex_usage.read_task_statuses(
                root,
                now=datetime(2026, 5, 29, 9, 2, 0, tzinfo=timezone.utc),
            )

            self.assertEqual([task.title for task in tasks], ["第二个运行任务", "第一个运行任务"])

    def test_recently_written_session_stays_in_task_list_without_using_audit_body(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            current = day_dir / "rollout-current.jsonl"
            background = day_dir / "rollout-background.jsonl"
            current.write_text(
                '{"timestamp":"2026-05-29T09:59:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"当前任务"}}\n'
                '{"timestamp":"2026-05-29T09:59:30.000Z","type":"event_msg",'
                '"payload":{"type":"agent_message","message":"当前任务状态"}}\n',
                encoding="utf-8",
            )
            background.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                        '"payload":{"type":"user_message","message":"后台任务"}}',
                        '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"后台任务状态"}}',
                        '{"timestamp":"2026-05-29T09:55:00.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"{\\"outcome\\":\\"allow\\"}"}}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            current_mtime = datetime(2026, 5, 29, 9, 59, 30, tzinfo=timezone.utc).timestamp()
            background_mtime = datetime(2026, 5, 29, 9, 55, 0, tzinfo=timezone.utc).timestamp()
            os.utime(current, (current_mtime, current_mtime))
            os.utime(background, (background_mtime, background_mtime))

            tasks = sync_codex_usage.read_task_statuses(
                root,
                now=datetime(2026, 5, 29, 10, 0, 0, tzinfo=timezone.utc),
            )

            self.assertEqual([task.title for task in tasks], ["当前任务", "后台任务"])
            self.assertEqual(tasks[1].status, "RUNNING")
            self.assertEqual(tasks[1].age, "5m")
            self.assertEqual(tasks[1].body, "后台任务状态")

    def test_read_task_statuses_prefers_codex_thread_cards_over_recent_session_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            state_db = root / "state.sqlite"
            session_index = root / "session_index.jsonl"
            current_session = root / "current.jsonl"
            export_session = root / "export.jsonl"
            noisy_session = root / "2026" / "05" / "29" / "rollout-noisy.jsonl"
            noisy_session.parent.mkdir(parents=True)
            current_session.write_text(
                '{"timestamp":"2026-05-29T10:00:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"最新用户消息不应该作为标题"}}\n'
                '{"timestamp":"2026-05-29T10:00:30.000Z","type":"event_msg",'
                '"payload":{"type":"agent_message","message":"当前线程状态"}}\n',
                encoding="utf-8",
            )
            export_session.write_text(
                '{"timestamp":"2026-05-29T09:55:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"导出问题"}}\n'
                '{"timestamp":"2026-05-29T09:55:30.000Z","type":"event_msg",'
                '"payload":{"type":"agent_message","message":"可以，一次性导出 5 个组织没问题"}}\n',
                encoding="utf-8",
            )
            noisy_session.write_text(
                '{"timestamp":"2026-05-29T10:01:00.000Z","type":"event_msg",'
                '"payload":{"type":"user_message","message":"不应该混入的审核会话"}}\n',
                encoding="utf-8",
            )
            os.utime(noisy_session, (datetime(2026, 5, 29, 10, 1, tzinfo=timezone.utc).timestamp(),) * 2)
            session_index.write_text(
                "\n".join(
                    [
                        '{"id":"current-thread","thread_name":"调整MODEL与底部信息布局",'
                        '"updated_at":"2026-05-29T10:00:00Z"}',
                        '{"id":"export-thread","thread_name":"数据导出",'
                        '"updated_at":"2026-05-29T09:55:00Z"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with sqlite3.connect(state_db) as db:
                db.execute(
                    "create table threads ("
                    "id text primary key, rollout_path text, updated_at integer, source text, "
                    "thread_source text, title text, preview text, archived integer)"
                )
                db.executemany(
                    "insert into threads values (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            "current-thread",
                            str(current_session),
                            1780048800,
                            "vscode",
                            "user",
                            "旧标题",
                            "当前 preview",
                            0,
                        ),
                        (
                            "export-thread",
                            str(export_session),
                            1780048500,
                            "vscode",
                            None,
                            "你到 jumpserver-comjs 这个jumpserver上，帮我看看有哪些主机？",
                            "导出 preview",
                            0,
                        ),
                        (
                            "older-thread",
                            str(export_session),
                            1780048200,
                            "vscode",
                            "user",
                            "不应该显示的第三张卡片",
                            "第三张 preview",
                            0,
                        ),
                    ],
                )

            tasks = sync_codex_usage.read_task_statuses(
                root,
                state_db=state_db,
                session_index=session_index,
                now=datetime(2026, 5, 29, 10, 2, tzinfo=timezone.utc),
            )

            self.assertEqual([task.title for task in tasks], ["调整MODEL与底部信息布局", "数据导出"])
            self.assertEqual(tasks[0].body, "当前线程状态")
            self.assertEqual(tasks[1].body, "可以，一次性导出 5 个组织没问题")

    def test_read_task_status_ignores_approval_audit_messages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            session = day_dir / "rollout-latest.jsonl"
            session.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                        '"payload":{"type":"user_message","message":"按照方案A来做，第二个页面需要能展示正在运行任务的状态"}}',
                        '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"正在实现滑屏和任务状态页。"}}',
                        '{"timestamp":"2026-05-29T09:01:00.000Z","type":"event_msg",'
                        '"payload":{"type":"user_message","message":"The following is the Codex agent history added since your last approval assessment."}}',
                        '{"timestamp":"2026-05-29T09:01:05.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"{\\"risk_level\\":\\"medium\\",\\"user_authorization\\":\\"high\\",\\"outcome\\":\\"allow\\"}"}}',
                        '{"timestamp":"2026-05-29T09:01:10.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"{\\"outcome\\":\\"allow\\"}"}}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            task = sync_codex_usage.read_task_status(
                root,
                now=datetime(2026, 5, 29, 9, 1, 20, tzinfo=timezone.utc),
            )

            self.assertEqual(task.title, "按照方案A来做，第二个页面需要能展示正在运行任务的状态")
            self.assertEqual(task.body, "正在实现滑屏和任务状态页。")

    def test_approval_audit_messages_do_not_refresh_task_activity_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            session = day_dir / "rollout-latest.jsonl"
            session.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T09:00:00.000Z","type":"event_msg",'
                        '"payload":{"type":"user_message","message":"旧任务"}}',
                        '{"timestamp":"2026-05-29T09:00:30.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"旧任务状态"}}',
                        '{"timestamp":"2026-05-29T09:30:00.000Z","type":"event_msg",'
                        '"payload":{"type":"agent_message","message":"{\\"outcome\\":\\"allow\\"}"}}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            old_mtime = datetime(2026, 5, 29, 8, 0, 0, tzinfo=timezone.utc).timestamp()
            os.utime(session, (old_mtime, old_mtime))

            task = sync_codex_usage.read_task_status(
                root,
                now=datetime(2026, 5, 29, 9, 31, 0, tzinfo=timezone.utc),
            )

            self.assertEqual(task.status, "IDLE")
            self.assertEqual(task.body, "旧任务状态")

    def test_ble_page_exposes_web_bluetooth_sender(self) -> None:
        html = sync_codex_usage.ble_page_html()

        self.assertIn(sync_codex_usage.BLE_SERVICE_UUID, html)
        self.assertIn(sync_codex_usage.BLE_CHARACTERISTIC_UUID, html)
        self.assertIn("setInterval(syncOnce, 15000)", html)
        self.assertIn("const BLE_CHUNK_BYTES = 16;", html)
        self.assertIn("slice(offset, offset + BLE_CHUNK_BYTES)", html)
        self.assertIn("let syncing = false;", html)
        self.assertIn("if (syncing)", html)
        self.assertIn("syncing = true;", html)
        self.assertIn("syncing = false;", html)
        self.assertIn("await writeLine(packet)", html)
        self.assertNotIn('packet.trim().split("|").slice(1)', html)
        self.assertNotIn('`CUX|${field}\\n`', html)
        self.assertIn("writeValueWithoutResponse", html)
        self.assertIn("writeValueWithResponse", html)
        self.assertLess(html.index("writeValueWithResponse"), html.index("writeValueWithoutResponse"))
        self.assertIn("navigator.bluetooth.getDevices", html)
        self.assertIn("gattserverdisconnected", html)
        self.assertIn("disconnectDevice", html)
        self.assertIn('line.endsWith("\\n")', html)
        self.assertIn('`${line}\\n`', html)

    def test_estimate_activity_minutes_caps_long_idle_gaps(self) -> None:
        with tempfile.TemporaryDirectory() as temp_raw:
            root = Path(temp_raw)
            day_dir = root / "2026" / "05" / "29"
            day_dir.mkdir(parents=True)
            session = day_dir / "rollout.jsonl"
            session.write_text(
                "\n".join(
                    [
                        '{"timestamp":"2026-05-29T00:00:00.000Z","type":"event_msg"}',
                        '{"timestamp":"2026-05-29T00:03:00.000Z","type":"event_msg"}',
                        '{"timestamp":"2026-05-29T01:00:00.000Z","type":"event_msg"}',
                        '{"timestamp":"2026-05-29T01:02:00.000Z","type":"event_msg"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            minutes = sync_codex_usage.estimate_activity_minutes(
                root,
                now=datetime(2026, 5, 29, 12, 0, tzinfo=timezone.utc),
                days=1,
            )

            self.assertEqual(minutes, 5)


if __name__ == "__main__":
    unittest.main()
