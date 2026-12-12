from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core.conversation.growth import (
    LOCAL_TIME,
    record_bluetooth_movement,
    record_listen,
    record_reminder_awards,
    record_turn,
    snapshot,
)
from core.conversation.study import StudyStore


class SinglePetGrowthTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "growth.sqlite3"
        self.now = datetime(2026, 11, 20, 23, 59, tzinfo=LOCAL_TIME)

    def test_mixed_turns_and_concurrent_retries(self):
        self.assertEqual(snapshot(self.now, self.path)["points"], 0)
        turns = ["voice1", "web:2", "voice3", "web:4", "voice5"] * 4
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda key: record_turn(key, self.now, self.path), turns))
        data = snapshot(self.now, self.path)
        self.assertEqual((data["rounds"], data["points"], data["todayPoints"]), (5, 7, 7))
        self.assertEqual([r["points"] for r in data["records"]], [2, 5])

    def test_midnight_resets_only_daily_progress(self):
        for i in range(61):
            record_turn(str(i), self.now, self.path)
        today = snapshot(self.now, self.path)
        self.assertEqual((today["rounds"], today["todayPoints"]), (61, 15))
        self.assertEqual([r["points"] for r in today["records"]], [2, 2, 2, 2, 2, 5])
        self.assertEqual(next(task[2:] for task in today["tasks"] if task[0] == "来回对话"),
                         ("已完成 5 / 5 次", {"complete": True, "detail": "今日已达上限"}))
        tomorrow = self.now + timedelta(minutes=1)
        record_turn("1", tomorrow, self.path)
        data = snapshot(tomorrow, self.path)
        self.assertEqual((data["points"], data["rounds"], data["todayPoints"]), (15, 0, 0))
        self.assertEqual(next(task[2:] for task in data["tasks"] if task[0] == "来回对话"),
                         ("已完成 0 / 5 次", {"complete": False, "detail": "本组 0 / 5 轮"}))
        record_turn("new", tomorrow, self.path)
        self.assertEqual(snapshot(tomorrow, self.path)["points"], 20)

    def test_reminder_receipt_replays_once_and_uses_the_day_it_rang(self):
        midnight = self.now + timedelta(minutes=1)
        receipt = {"day": self.now.date().isoformat(), "confirmedAt": int(midnight.timestamp()*1000)}
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: record_reminder_awards([receipt], self.path), range(5)))
        data = snapshot(self.now, self.path)
        self.assertEqual((data["points"], data["todayPoints"], len(data["records"])), (1, 1, 1))
        self.assertEqual(snapshot(midnight, self.path)["todayPoints"], 0)

    def test_reminder_points_share_the_daily_cap(self):
        for i in range(25):
            record_turn(str(i), self.now, self.path)
        for i in range(3):
            record_listen(f"song:{i}", self.now, self.path)
        focus = StudyStore(self.path, {"mode": "standard", "revision": 0})
        start = self.now - timedelta(minutes=20)
        focus.update(target="study", action="start", now=start)
        focus.update(action="finish", now=self.now)
        receipt = {"day": self.now.date().isoformat(), "confirmedAt": int(self.now.timestamp()*1000)}
        record_reminder_awards([receipt], self.path)
        data = snapshot(self.now, self.path)
        self.assertEqual(data["todayPoints"], 25)
        self.assertEqual(next(task[2] for task in data["tasks"] if task[0] == "确认日程提醒"), "已确认")

    def test_bluetooth_counts_partial_minutes_and_caps_each_day(self):
        def task(at):
            return next(row[2:] for row in snapshot(at, self.path)["tasks"] if row[0] == "蓝牙控制移动")

        for index in range(7):
            record_bluetooth_movement(f"morning:{index}", 5_000, self.now, self.path)
        record_bluetooth_movement("morning:0", 5_000, self.now, self.path)
        self.assertEqual(task(self.now), ("已完成 0 / 5 次", {"complete": False, "detail": "本组 35 / 60 秒"}))
        for index in range(60):
            record_bluetooth_movement(f"afternoon:{index}", 5_000, self.now, self.path)
        data = snapshot(self.now, self.path)
        self.assertEqual((data["points"], data["todayPoints"]), (5, 5))
        self.assertEqual(task(self.now), ("已完成 5 / 5 次", {"complete": True, "detail": "今日已达上限"}))
        self.assertEqual([r["reason"] for r in data["records"]], ["蓝牙控制移动满 1 分钟"] * 5)
        tomorrow = self.now + timedelta(days=1)
        record_bluetooth_movement("tomorrow:0", 7_000, tomorrow, self.path)
        self.assertEqual(task(tomorrow), ("已完成 0 / 5 次", {"complete": False, "detail": "本组 7 / 60 秒"}))
        self.assertEqual(snapshot(tomorrow, self.path)["points"], 5)

    def test_bluetooth_shares_daily_points_cap(self):
        for i in range(25):
            record_turn(str(i), self.now, self.path)
        for i in range(3):
            record_listen(f"song:{i}", self.now, self.path)
        for i in range(12):
            record_bluetooth_movement(f"first:{i}", 5_000, self.now, self.path)
        receipt = {"day": self.now.date().isoformat(), "confirmedAt": int(self.now.timestamp()*1000)}
        record_reminder_awards([receipt], self.path)
        focus = StudyStore(self.path, {"mode": "standard", "revision": 0})
        focus.update(target="study", action="start", now=self.now-timedelta(minutes=20))
        focus.update(action="finish", now=self.now)
        for i in range(12):
            record_bluetooth_movement(f"second:{i}", 5_000, self.now, self.path)
        data = snapshot(self.now, self.path)
        self.assertEqual(data["todayPoints"], 25)
        self.assertEqual(len([r for r in data["records"] if r["reason"] == "蓝牙控制移动满 1 分钟"]), 1)
        self.assertEqual(next(row[2] for row in data["tasks"] if row[0] == "蓝牙控制移动"), "已完成 2 / 5 次")


class ReplyCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_bluetooth_reports_share_heartbeat_ledger_and_finish_once(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock, patch

        from core.conversation.growth import bluetooth_movement_progress, bluetooth_movement_waiting
        from core.handle.textHandler.pingMessageHandler import PingMessageHandler
        from core.handle.textMessageProcessor import TextMessageProcessor

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            now = datetime(2026, 11, 20, 12, tzinfo=LOCAL_TIME)
            conn = SimpleNamespace(config={"enable_websocket_ping": True}, features={"bluetooth_movement_live": True},
                                   device_id="pet", logger=Mock(), websocket=SimpleNamespace(send=AsyncMock()))
            conn.server = SimpleNamespace(device_handlers={"pet": conn})
            ping = PingMessageHandler()
            processor = TextMessageProcessor(Mock())

            def counters(seconds):
                return {"uptimeMs": 10_000 + seconds * 1000, "movementMs": seconds * 1000}

            async def heartbeat(seconds):
                await ping.handle(conn, {"type": "ping", "bluetoothMovement": counters(seconds)})

            async def live(report, active=True):
                await processor.process_message(conn, json.dumps({
                    "type": "bluetooth_movement", "bluetoothMovement": report, "active": active,
                }))

            with patch("core.conversation.growth.time.monotonic_ns") as clock, \
                    patch("core.conversation.growth.datetime", wraps=datetime) as wall, \
                    patch("core.conversation.growth.record_bluetooth_movement",
                          side_effect=lambda key, ms, at: record_bluetooth_movement(key, ms, at, path)):
                wall.now.return_value = now
                clock.return_value = 0
                await heartbeat(0)
                for second in range(1, 60):
                    clock.return_value = second * 1_000_000_000
                    await live(counters(second))
                    if second % 5 == 0:
                        await heartbeat(second)
                self.assertEqual(bluetooth_movement_progress(now, path)["quota"]["detail"], "本组 59 / 60 秒")
                self.assertFalse(bluetooth_movement_waiting(conn))
                clock.return_value = 60_000_000_000
                await live(counters(60), active=False)
                await heartbeat(60)
                await live(counters(60), active=False)
                self.assertEqual(bluetooth_movement_progress(now, path)["completed"], 1)
                self.assertEqual(snapshot(now, path)["todayPoints"], 1)
                clock.return_value = 64_000_000_000
                await live(None)
                self.assertTrue(bluetooth_movement_waiting(conn))
                clock.return_value = 74_000_000_000
                await live(counters(74))
                self.assertEqual(bluetooth_movement_progress(now, path)["quota"]["detail"], "本组 0 / 60 秒")

    async def test_device_heartbeat_only_counts_continuous_measured_movement(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock, patch

        from core.handle.textHandler.pingMessageHandler import PingMessageHandler

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            now = datetime(2026, 11, 20, 12, tzinfo=LOCAL_TIME)
            conn = SimpleNamespace(config={"enable_websocket_ping": True}, features={}, device_id="pet",
                                   logger=Mock(), websocket=SimpleNamespace(send=AsyncMock()))
            conn.server = SimpleNamespace(device_handlers={"pet": conn})
            handler = PingMessageHandler()
            samples = [
                (0, 10_000, 4_000),     # Establish a baseline.
                (5_000, 15_000, 4_000), # Idle.
                (10_000, 20_000, 6_000),
                (11_000, 20_000, 6_000), # Duplicate UART sample.
                (14_000, 15_000, 4_000), # Earlier sample must not be counted again.
                (20_000, 30_000, 7_000),
                (25_000, None, None),    # Missing UART data.
                (30_000, 40_000, 10_000),
                (35_000, 45_000, 11_000),
                (40_000, 600, 200),     # STM32 reboot.
                (45_000, 5_600, 200),
                (50_000, 10_600, 9_000), # Impossible movement delta.
                (55_000, 15_600, 10_000),
                (75_000, 35_600, 25_000), # No heartbeat for 20 seconds.
                (80_000, 40_600, 30_000),
                *((t, None, None) for t in range(85_000, 110_000, 5_000)),
                (110_000, 70_600, 60_000), # Heartbeats continued for 30 seconds without UART data.
                *((t, None, None) for t in range(115_000, 130_000, 5_000)),
                (130_000, 90_600, 80_000), # Cumulative measured movement crosses one minute.
                *((t, None, None) for t in range(135_000, 190_000, 5_000)),
                (190_000, 150_645, 94_866), # Observed 60.045-second gap between measurements.
                (195_000, None, None),
                (200_000, 161_656, 97_982),
            ]
            with patch("core.conversation.growth.time.monotonic_ns") as clock, \
                    patch("core.conversation.growth.datetime", wraps=datetime) as wall, \
                    patch("core.conversation.growth.record_bluetooth_movement",
                          side_effect=lambda key, ms, at: record_bluetooth_movement(key, ms, at, path)) as record:
                wall.now.return_value = now
                for observed, uptime, movement in samples:
                    clock.return_value = observed * 1_000_000
                    message = {"type": "ping"}
                    if uptime is not None:
                        message["bluetoothMovement"] = {"uptimeMs": uptime, "movementMs": movement}
                    await handler.handle(conn, message)
            self.assertEqual([call.args[1] for call in record.call_args_list[-2:]], [14_866, 3_116])
            data = snapshot(now, path)
            task = next(row for row in data["tasks"] if row[0] == "蓝牙控制移动")
            self.assertEqual(task[2], "已完成 1 / 5 次")
            self.assertEqual(task[3]["detail"], "本组 19 / 60 秒")
            self.assertEqual(data["todayPoints"], 1)
            self.assertEqual(conn.websocket.send.await_count, len(samples))

    async def test_reminder_sync_rechecks_the_midnight_overlap_without_duplicating_awards(self):
        from unittest.mock import AsyncMock, patch
        from core.conversation.growth import sync_reminder_awards

        moment = datetime(2026, 11, 23, 0, 0, 10, tzinfo=LOCAL_TIME)
        prior, current = [dict(day=day, confirmedAt=int(moment.timestamp()*1000))
                          for day in ("2026-11-22", "2026-11-23")]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            fetch = AsyncMock(side_effect=[[current], [prior, current]])
            with patch("core.reminders.client.growth_awards", fetch):
                await sync_reminder_awards(path)
                await sync_reminder_awards(path)
            self.assertEqual([call.args[0] for call in fetch.await_args_list], ["1970-01-01", "2026-11-22"])
            data = snapshot(moment, path)
            self.assertEqual((data["points"], data["todayPoints"], len(data["records"])), (2, 1, 2))

    async def test_only_bound_uninterrupted_audio_turns_reach_ledger(self):
        from unittest.mock import AsyncMock, patch
        from types import SimpleNamespace
        from core.conversation.growth import bind_turn, user_dialogue
        from core.handle.sendAudioHandle import sendAudioMessage
        from core.providers.tts.dto.dto import SentenceType
        from test_reminder_handler import connection

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.db"
            async def save(conn, key):
                record_turn(key, path=path)
            with patch("core.conversation.growth.save_completed", save), \
                    patch("core.handle.sendAudioHandle.sendAudio", new_callable=AsyncMock), \
                    patch("core.handle.sendAudioHandle.send_tts_message", new_callable=AsyncMock):
                for i in range(8):
                    conn = connection()
                    conn.close_after_chat = False
                    conn.sentence_id = f"sentence-{i}"
                    token = user_dialogue.set(i != 0)  # Wake greeting
                    try:
                        if i % 2:
                            conn.web_chat_tracking = SimpleNamespace(id=str(i), status="server_done", sentence=conn.sentence_id)
                        bind_turn(conn, web=bool(i % 2))
                    finally:
                        user_dialogue.reset(token)
                    conn.client_abort = i == 1
                    if i != 2:  # No audio was produced
                        await sendAudioMessage(conn, SentenceType.MIDDLE, b"audio", None)
                    await sendAudioMessage(conn, SentenceType.LAST, [], None)
                    await sendAudioMessage(conn, SentenceType.LAST, [], None)
            data = snapshot(path=path)
            self.assertEqual((data["points"], data["rounds"]), (7, 5))
