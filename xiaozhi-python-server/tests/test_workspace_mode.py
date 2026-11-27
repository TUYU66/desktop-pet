import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from core.conversation.workspace_mode import (
    MUSIC_SCOPE_PROMPT, STUDY_FOCUS_PROMPT, STUDY_WAKE_PROMPT, WorkspaceMode, route_input, spoken_mode,
)


class WorkspaceModeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "mode.json"
        self.devices = {}
        self.workspace = WorkspaceMode(self.devices, self.path)
        self.conn = SimpleNamespace(config={}, server=SimpleNamespace(workspace_mode=self.workspace))
        self.devices["pet"] = self.conn

    async def test_shared_selection_and_reconnect(self):
        self.assertEqual(self.workspace.state["mode"], "standard")
        for phrase, expected in [("切到专注模式", "study"), ("请切换到音乐模式。", "music"),
                                 ("切回闲聊模式", "chat"), ("切回标准模式", "standard")]:
            self.assertIsNotNone(await route_input(self.conn, phrase))
            self.assertEqual(self.workspace.state["mode"], expected)
        restored = WorkspaceMode({}, self.path)
        self.assertEqual(restored.state, {"mode": "standard", "revision": 4})
        self.assertIsNone(spoken_mode("不要切到音乐模式"))
        self.assertIsNone(spoken_mode("如何切到工作模式？"))
        self.assertEqual(spoken_mode("切到学习／工作模式"), "study")
        self.assertEqual(spoken_mode("小兰，切到工作模式", "小兰"), "study")
        self.assertEqual(spoken_mode("小兰，切回到专注模式", "小兰"), "study")

    async def test_topic_is_scoped_to_current_chat(self):
        await self.workspace.select("chat")
        self.assertIsNone(await route_input(self.conn, "你好"))
        self.assertIsNone(await route_input(self.conn, "聊天主题：旅行"))
        initial = self.workspace.topic
        self.assertEqual(initial["title"], "旅行")
        self.assertEqual(WorkspaceMode({}, self.path).topic, initial)
        await route_input(self.conn, "聊天主题：美食")
        self.assertEqual(self.workspace.topic["since"], initial["since"])
        await self.workspace.select("standard")
        await self.workspace.select("chat")
        self.assertIsNone(self.workspace.topic)

    async def test_only_new_boot_resets_mode_and_focus_session(self):
        boot = "abcdef1234567890"
        await self.workspace.device_connected("pet", self.conn, boot)
        await self.workspace.select("study")
        previous = await self.workspace.study()
        restored = WorkspaceMode({}, self.path)
        await restored.device_connected("pet", self.conn, boot)
        self.assertEqual((await restored.study())["id"], previous["id"])
        await restored.device_connected("pet", self.conn, "abcdef1234567891")
        self.assertEqual(restored.state["mode"], "standard")
        await restored.select("study")
        self.assertNotEqual((await restored.study())["id"], previous["id"])

    async def test_offline_timer_actions_cannot_create_an_experience_record(self):
        from core.conversation.growth import companion_activity

        self.devices.clear()
        await self.workspace.select("study")
        session = await self.workspace.study()
        self.assertFalse(session["deviceConnected"])
        for action in ("start", "restart", "resume", "finish"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "请先连接设备"):
                await self.workspace.study(action, session["id"])
        self.assertEqual((await self.workspace.study())["status"], "ready")
        self.assertEqual(companion_activity(self.workspace.store.path)["studies"], 0)

    async def test_disconnect_pauses_until_same_boot_reconnects_and_user_resumes(self):
        from core.conversation.growth import LOCAL_TIME, companion_activity

        boot = "abcdef1234567890"
        start = datetime(2026, 11, 25, 9, tzinfo=LOCAL_TIME)
        with (
            patch("core.conversation.study.datetime", wraps=datetime) as store_clock,
            patch("core.conversation.workspace_mode.datetime", wraps=datetime) as connection_clock,
        ):
            store_clock.now.return_value = connection_clock.now.return_value = start
            await self.workspace.device_connected("pet", self.conn, boot)
            await self.workspace.select("study")
            started = await self.workspace.study("start")
            store_clock.now.return_value = connection_clock.now.return_value = start + timedelta(minutes=12)
            await self.workspace.device_disconnected("pet", self.conn)
            store_clock.now.return_value = connection_clock.now.return_value = start + timedelta(minutes=45)
            session = await self.workspace.study()
            self.assertEqual((session["status"], session["elapsedMs"], session["deviceConnected"]), ("paused", 720_000, False))
            with self.assertRaisesRegex(ValueError, "请先连接设备"):
                await self.workspace.study("finish", started["id"])
            replacement = SimpleNamespace(config={})
            await self.workspace.device_connected("pet", replacement, boot)
            await self.workspace.device_disconnected("pet", self.conn)  # A stale close must leave the replacement online.
            session = await self.workspace.study()
            self.assertEqual((session["id"], session["status"], session["deviceConnected"]), (started["id"], "paused", True))
            await self.workspace.study("resume", started["id"])
            store_clock.now.return_value = connection_clock.now.return_value = start + timedelta(minutes=53)
            finished = await self.workspace.study("finish", started["id"])
        self.assertEqual(finished["elapsedMs"], 1_200_000)
        self.assertEqual(companion_activity(self.workspace.store.path)["studies"], 1)

    async def test_short_switch_command_is_handled_before_player_commands(self):
        self.conn.local_music = SimpleNamespace(state="stopped", preparing=None, command=AsyncMock())
        self.assertEqual(await route_input(self.conn, "切换音乐模式。"), "已切换到音乐模式，让我们一起听歌吧")
        self.assertEqual(self.workspace.state["mode"], "music")
        self.conn.local_music.command.assert_not_awaited()
        self.assertIsNone(spoken_mode("切换为随机播放模式"))
        self.assertIsNone(spoken_mode("不要切换音乐模式"))

    async def test_exit_confirmation_preserves_session_and_rejects_stale_confirmation(self):
        from core.conversation.workspace_mode import StudyExitRequired
        await self.workspace.select("study")
        session = await self.workspace.study("start")
        with self.assertRaises(StudyExitRequired) as challenge:
            await self.workspace.select("music")
        await route_input(self.conn, "切到音乐模式")
        await route_input(self.conn, "取消")
        self.assertEqual((await self.workspace.study())["status"], "running")
        self.assertIsNone(self.workspace.snapshot()["studyResumeUntil"])
        self.assertEqual(await route_input(self.conn, "确定"), STUDY_FOCUS_PROMPT)
        await route_input(self.conn, "切到音乐模式")
        self.assertIn("已切换到音乐模式", await route_input(self.conn, "确定。"))
        self.assertEqual(self.workspace.state["mode"], "music")
        snapshot = self.workspace.snapshot()
        self.assertGreater(snapshot["studyResumeUntil"], snapshot["serverNow"])
        with patch("core.conversation.workspace_mode.time.time_ns", return_value=snapshot["studyResumeUntil"] * 1_000_000):
            self.assertIsNone(self.workspace.snapshot()["studyResumeUntil"])
        await self.workspace.select("study")
        returned = await self.workspace.study()
        self.assertEqual((returned["id"], returned["status"]), (session["id"], "paused"))
        self.assertIsNone(self.workspace.snapshot()["studyResumeUntil"])
        with self.assertRaises(ValueError):
            await self.workspace.select("music", confirmation=challenge.exception.confirmation)

    async def test_playlist_preference_survives_reopen_before_playback(self):
        await self.workspace.select("study")
        await self.workspace.study("light_playlist", playlist="local")
        await self.workspace.study("playback_mode", playlist="local", playback_mode="shuffle")
        restored = WorkspaceMode({}, self.path)
        self.assertEqual((await restored.study())["playbackMode"], "shuffle")
        await restored.study("light_playlist", playlist="90")
        self.assertEqual((await restored.study())["playbackMode"], "sequence")

    async def test_mode_selector_announces_only_committed_changes(self):
        self.conn.tts = object()
        self.conn.client_is_speaking = False
        with patch("core.conversation.feedback.say", new_callable=AsyncMock) as say:
            state = await self.workspace.select("music", announce=True)
            await self.workspace.select("music", announce=True)
            say.assert_awaited_once_with(self.conn, "已切换到音乐模式，让我们一起听歌吧", count_turn=False)
            self.assertEqual(state["revision"], 1)
            say.reset_mock()
            reply = await route_input(self.conn, "进入学习模式")
            self.assertEqual("已切换到专注模式。准备好了就说“开始专注”。", reply)
            say.assert_not_awaited()  # The voice handler speaks the returned reply.
            reply = await route_input(self.conn, "进入闲聊模式", web=True)
            self.assertIn("聊会儿天", reply)
            say.assert_not_awaited()  # The web chat handler speaks it on the requesting device.

    async def test_voice_and_web_control_the_same_focus_session(self):
        await route_input(self.conn, "进入工作模式")
        self.assertEqual((await self.workspace.study())["status"], "ready")
        self.assertEqual(await route_input(self.conn, "开始学习"), "开始计时了。")
        session = await self.workspace.study()
        await route_input(self.conn, "暂停学习。")
        self.assertEqual((await self.workspace.study())["status"], "paused")
        await self.workspace.study("resume", session["id"])
        await route_input(self.conn, "确认完成本次学习")
        ended = await self.workspace.study()
        self.assertEqual((ended["id"], ended["status"], ended["award"]), (session["id"], "ended", 0))

    async def test_mode_prompts_follow_current_role_for_web_and_voice(self):
        roles = [{"id": "pet", "style": "lively"}, {"id": "other", "style": "witty"}]
        self.conn.config.update(activeRole="pet", roles=roles)
        self.assertEqual(await route_input(self.conn, "进入专注模式", web=True),
                         "专注模式准备好啦。你说「开始专注」，我就计时。")
        self.assertEqual(await route_input(self.conn, "开始专注"), "开始计时啦，咱们慢慢来。")
        self.conn.config["activeRole"] = "other"
        answer = await route_input(self.conn, "切到音乐模式")
        self.assertEqual(answer, "切过去，计时就先停。要切到音乐模式吗？")
        self.assertEqual(await route_input(self.conn, "确定", web=True), "音乐模式开好了。行，第一首你来挑。")
        self.assertEqual(await route_input(self.conn, "回到专注模式"),
                         "回来了？计时还在原地等你。说「继续专注」就接着走。")
        self.assertEqual((await self.workspace.study())["status"], "paused")

    async def test_focus_finish_awards_points_without_announcing_them(self):
        from core.conversation.growth import LOCAL_TIME, STUDY_AWARD, STUDY_MINUTES

        start = datetime(2026, 11, 24, 10, tzinfo=LOCAL_TIME)
        with (
            patch("core.conversation.study.datetime", wraps=datetime) as store_clock,
            patch("core.conversation.workspace_mode.datetime", wraps=datetime) as connection_clock,
        ):
            store_clock.now.return_value = connection_clock.now.return_value = start
            await self.workspace.select("study")
            await self.workspace.study("start")
            store_clock.now.return_value = connection_clock.now.return_value = start + timedelta(minutes=STUDY_MINUTES)
            self.assertEqual(await route_input(self.conn, "结束专注"), "这次专注结束了。")
            self.assertEqual((await self.workspace.study())["award"], STUDY_AWARD)

    async def test_play_intent_and_exit_during_playback(self):
        self.assertIsNone(await route_input(self.conn, "播放音乐"))
        self.assertEqual(self.workspace.state["mode"], "music")
        self.assertIn("音乐模式", await route_input(self.conn, "今天天气怎么样"))
        self.conn.local_music = SimpleNamespace(state="playing", preparing=None, command=AsyncMock())
        await asyncio.gather(self.workspace.select("standard"), self.workspace.select("study"))
        self.conn.local_music.command.assert_awaited_once_with("pause")
        self.assertEqual(self.workspace.state, {"mode": "study", "revision": 3})
        with self.assertRaises(ValueError):
            await self.workspace.select("other")
        self.assertEqual(self.workspace.state["mode"], "study")

    async def test_study_allows_controls_and_reminders_but_blocks_qa_on_both_inputs(self):
        await self.workspace.select("study")
        self.conn.config['customWakeWord'] = '小兰小兰'
        self.assertEqual(await route_input(self.conn, '小兰小兰。'), STUDY_WAKE_PROMPT)
        blocked = ('陪我聊聊天吧', '可以讲一个故事吗', '我已经忙完了', '今天天气怎么样', '帮我站起来',
                   '先暂停音乐然后站起来', '为什么电阻会发热？', '听不懂刚才的解法', '解释这个笑话里的双关')
        allowed = ('十分钟后提醒我喝水', '明早七点设个闹钟', '小兰小兰，播放轻音乐',
                   '随机播放', '上一首', '暂停轻音乐')
        for web in (False, True):
            for text in blocked:
                with self.subTest(web=web, text=text):
                    self.assertEqual(await route_input(self.conn, text, web=web), STUDY_FOCUS_PROMPT)
            for text in allowed:
                with self.subTest(web=web, text=text):
                    self.assertIsNone(await route_input(self.conn, text, web=web))
        self.assertEqual(self.workspace.state["mode"], "study")

    async def test_wake_does_not_consume_exit_confirmation_and_only_commands_apply(self):
        await self.workspace.select('study')
        self.conn.config['customWakeWord'] = '小兰小兰'
        await route_input(self.conn, '开始学习')
        await route_input(self.conn, '切到音乐模式', web=True)
        self.assertEqual(await route_input(self.conn, '确定？'), STUDY_FOCUS_PROMPT)
        self.assertEqual(self.workspace.state['mode'], 'study')
        await route_input(self.conn, '切到音乐模式', web=True)
        self.assertEqual(await route_input(self.conn, '小兰小兰'), STUDY_WAKE_PROMPT)
        self.assertIn('已切换到音乐模式', await route_input(self.conn, '小兰小兰，好,确定。'))
        self.assertEqual(await route_input(self.conn, '切回学习模式', web=True),
                         '回到专注模式了，计时还暂停着。准备好了就说“继续专注”。')
        self.assertEqual((await self.workspace.study())['status'], 'paused')
        await route_input(self.conn, '继续学习')
        self.assertEqual((await self.workspace.study())['status'], 'running')
        await route_input(self.conn, '结束学习')
        await route_input(self.conn, '切回标准模式')
        self.assertIsNone(await route_input(self.conn, '确定'))

    async def test_music_scope_is_enforced_even_without_active_playback(self):
        self.conn.reminder_response_until = float('inf')
        for web in (False, True):
            await self.workspace.select('music')
            for text in ('当前播放状态', '现在放的是哪一首', '随机播放', '查找晴天', '在网易云找晴天然后播放', '播放第二首'):
                with self.subTest(web=web, text=text):
                    self.assertIsNone(await route_input(self.conn, text, web=web))
            for text in ('讲个笑话', '查找附近餐厅', '明天提醒我拿快递', '解释二次方程', '暂停播放然后站起来',
                         '在网易云播放《晴天》，顺便查天气'):
                with self.subTest(web=web, text=text):
                    self.assertEqual(await route_input(self.conn, text, web=web), MUSIC_SCOPE_PROMPT)
            await route_input(self.conn, '切回到标准模式', web=web)
            self.assertIsNone(await route_input(self.conn, '解释二次方程', web=web))

    async def test_casual_music_request_switches_from_both_modes(self):
        for mode, text in (("standard", "给我来首歌"), ("chat", "我想听点音乐")):
            await self.workspace.select(mode)
            self.assertIsNone(await route_input(self.conn, text))
            self.assertEqual(self.workspace.state["mode"], "music")
