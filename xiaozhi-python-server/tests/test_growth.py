from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core.conversation.growth import LOCAL_TIME, record_listen, record_reminder_awards, record_turn, snapshot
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


class ReplyCompletionTests(unittest.IsolatedAsyncioTestCase):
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
