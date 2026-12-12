from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from core.conversation.growth import LOCAL_TIME, companion_activity, record_listen, record_reminder_awards, record_turn, snapshot
from core.conversation.study import StudyStore


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "growth.sqlite3"
        self.initial = {"mode": "standard", "revision": 0}
        self.store = StudyStore(self.path, self.initial)
        self.start = datetime(2026, 11, 20, 22, tzinfo=LOCAL_TIME)
        self.session = self.step(0, target="study")
        self.step(0, action="start")

    def step(self, seconds, **args):
        return self.store.update(now=self.start + timedelta(seconds=seconds), **args)[1]

    def test_chat_history_boundary_survives_topic_changes_and_server_restart(self):
        def at(seconds):
            return self.start + timedelta(seconds=seconds)

        def millis(seconds):
            return int(at(seconds).timestamp() * 1000)

        state, _ = self.store.update(target="chat", now=at(10))
        self.assertEqual(state["chatSince"], millis(10))
        self.store.chat_topic(state["revision"], "第一个话题")
        topic = self.store.chat_topic(state["revision"], "第二个话题")
        self.store = StudyStore(self.path, self.initial)
        self.assertEqual(self.store.update(now=at(20))[0], dict(state, topic=topic))
        standard, _ = self.store.update(target="standard", now=at(30))
        self.assertNotIn("chatSince", standard)
        self.assertEqual(standard["chatResumeUntil"], millis(90))

        self.store = StudyStore(self.path, self.initial)
        resumed, _ = self.store.update(target="chat", now=at(89), initial_chat_title="新的自动话题")
        self.assertEqual(resumed["chatSince"], millis(10))
        self.assertEqual(resumed["chatGaps"], [[millis(30), millis(89)]])
        self.assertEqual(resumed["topic"], dict(topic, revision=resumed["revision"]))

        self.store.update(target="standard", now=at(100))
        fresh, _ = self.store.update(target="chat", now=at(160), initial_chat_title="新的自动话题")
        self.assertEqual(fresh["chatSince"], millis(160))
        self.assertEqual(fresh["chatGaps"], [])
        self.assertEqual(fresh["topic"]["title"], "新的自动话题")

    def test_break_interval_uses_active_time_and_persists(self):
        configured = self.step(30, action="break_interval", break_minutes=1)
        self.assertEqual(configured["breakOrigin"], 30000)
        self.step(50, action="pause")
        paused = self.step(150)
        self.assertEqual(paused["elapsedMs"] - paused["breakOrigin"], 20000)
        self.step(150, action="resume")
        due = self.step(190)
        self.assertEqual(due["elapsedMs"] - due["breakOrigin"], 60000)
        self.step(190, notified=1, session_id=due["id"])
        self.store = StudyStore(self.path, self.initial)
        self.assertEqual(self.step(191)["breakNotified"], 1)
        self.step(200, action="finish")
        restarted = self.step(210, action="restart")
        self.assertEqual((restarted["breakMinutes"], restarted["breakOrigin"], restarted["breakNotified"]), (1, 0, 0))

    def test_waits_for_start_and_restores_reminder_text(self):
        self.step(1, target="standard")
        self.step(62, target="study")
        self.step(70, action="break_interval", break_minutes=5, reminder_text="看看窗外")
        self.store = StudyStore(self.path, self.initial)
        waiting = self.step(670)
        self.assertEqual((waiting["status"], waiting["elapsedMs"], waiting["reminderText"]), ("ready", 0, "看看窗外"))
        with self.assertRaises(ValueError):
            self.step(671, action="finish")
        self.step(672, action="start")
        self.assertEqual(self.step(682, action="start")["elapsedMs"], 10000)

    def test_week_history_only_contains_confirmed_qualifying_sessions(self):
        self.step(0, action="light_playlist", playlist="901")
        self.assertFalse(self.step(1199, action="finish")["history"])
        self.step(1200, action="restart")
        self.step(1800, action="pause")
        self.step(1860, action="resume")
        completed = self.step(2460, action="finish")
        self.assertEqual([row["elapsedMs"] for row in completed["history"]], [1200000])
        self.assertEqual(len(self.step(6*86400)["history"]), 1)
        future = self.step(7*86400)
        self.assertEqual(future["history"], [])
        self.assertEqual(future["lightPlaylist"], "901")

    def test_companion_activity_counts_qualifying_sessions_and_filters_legacy_short_records(self):
        self.assertEqual(companion_activity(self.path)["studies"], 0)
        self.step(120, action="pause")
        self.step(240, action="finish")
        self.step(250, action="finish")
        self.step(300, action="restart")
        self.step(1500, action="finish")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT elapsed_ms FROM study_durations").fetchall(), [(1_200_000,)])
            db.execute("INSERT INTO study_durations VALUES (?,?)", ("old-short", 1_199_999))
            db.execute("INSERT INTO study_awards VALUES (?,?,?,?,?)",
                       ("legacy", "2026-11-18", "2026-11-18T21:00:00+08:00", 5, "学习陪伴"))
        record_turn("turn", self.start, self.path)
        record_turn("turn", self.start, self.path)
        record_listen("song", self.start, self.path)
        self.assertEqual(companion_activity(self.path), {
            "turns": 1, "songs": 1, "studies": 2, "studyElapsedMs": 1_200_000, "studiesWithoutDuration": 1,
        })
        growth = snapshot(self.start, self.path)
        self.assertIn("专注陪伴", [task[0] for task in growth["tasks"]])
        self.assertEqual(next(record["reason"] for record in growth["records"] if record["id"] == "legacy"), "专注陪伴")

    def test_pause_grace_and_restore(self):
        self.step(20, action="pause")
        self.step(30, target="music")
        self.store = StudyStore(self.path, self.initial)
        state, _ = self.store.update(now=self.start + timedelta(seconds=50), target="chat")
        self.assertEqual(state["studyResumeUntil"], int((self.start + timedelta(seconds=90)).timestamp() * 1000))
        resumed = self.step(89, target="study")
        self.assertEqual((resumed["status"], resumed["elapsedMs"]), ("paused", 20000))
        self.step(90, action="resume")
        self.step(100, target="chat")
        returned = self.step(101, target="study")
        self.assertEqual((returned["id"], returned["status"], returned["elapsedMs"]), (self.session["id"], "paused", 30000))
        self.assertEqual(self.step(105)["elapsedMs"], 30000)
        self.step(105, action="resume")
        self.assertEqual(self.step(106)["elapsedMs"], 31000)
        self.step(106, target="standard")
        fresh = self.step(166, target="study")
        self.assertEqual((fresh["status"], fresh["elapsedMs"]), ("ready", 0))
        self.assertNotEqual(fresh["id"], self.session["id"])
        with self.assertRaises(ValueError):
            self.step(167, action="finish", session_id=self.session["id"])

    def test_net_duration_and_concurrent_confirmation(self):
        self.assertEqual(self.step(1199, action="finish")["award"], 0)
        self.step(1200, action="restart")
        self.step(1800, action="pause")
        self.step(2000, action="resume")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.step(2600, action="finish"), range(2)))
        self.assertEqual(results[0], results[1])
        data = snapshot(self.start, self.path)
        self.assertEqual((data["studies"], data["points"], data["rounds"]), (1, 5, 0))

    def test_shared_allowance_and_midnight(self):
        for i in range(45):
            record_turn(str(i), self.start, self.path)
        for i in range(3):
            record_listen(f"song:{i}", self.start, self.path)
        record_reminder_awards([{"day": self.start.date().isoformat(),
                                 "confirmedAt": int(self.start.timestamp() * 1000)}], self.path)
        self.assertEqual(self.step(1200, action="finish")["award"], 4)
        self.step(1201, action="restart")
        self.step(1300, action="pause")
        after = self.step(7205)
        self.assertEqual((after["status"], after["elapsedMs"]), ("paused", 0))
        self.step(7210, action="resume")
        self.assertEqual(self.step(8410, action="finish")["award"], 5)
        self.assertEqual(snapshot(self.start, self.path)["todayPoints"], 25)

    def test_only_first_focus_session_awards_points_but_both_are_recorded(self):
        self.assertEqual(self.step(1200, action="finish")["award"], 5)
        self.step(1201, action="restart")
        second = self.step(2401, action="finish")
        self.assertEqual((second["award"], len(second["history"])), (0, 2))
        self.assertEqual(companion_activity(self.path)["studyElapsedMs"], 2_400_000)
        data = snapshot(self.start, self.path)
        self.assertEqual((data["studies"], data["todayPoints"]), (2, 5))
        self.assertEqual(next(task[2:] for task in data["tasks"] if task[0] == "专注陪伴"),
                         ("已完成 1 / 1 次", {"complete": True, "detail": "今日已达上限"}))
