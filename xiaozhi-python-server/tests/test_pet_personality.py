import json
from pathlib import Path
from types import SimpleNamespace
from threading import Event, Lock
import unittest
from unittest.mock import Mock, patch

from core.conversation.personality import PROFILES, VOICE_LINES, role_prompt, voice_line
from core.utils.prompt_manager import PromptManager


class PetPersonalityTests(unittest.TestCase):
    def test_selected_profile_replaces_legacy_text_in_both_prompt_paths(self):
        manager = PromptManager({}, Mock())
        manager.base_prompt_template = (Path(__file__).resolve().parents[1] / "agent-base-prompt.txt").read_text("utf8")
        manager._get_current_time_info = Mock(return_value=("2026-11-22", "星期日", ""))
        for style in PROFILES:
            with self.subTest(style=style):
                manager.config.update(activeRole="pet", roles=json.dumps([
                    {"id":"other", "style":"活泼可爱", "name":"其他宠物"},
                    {"id":"pet", "style":style, "name":"小兰", "userName":"小林", "prompt":"旧的短介绍"},
                ]))
                quick = manager.get_quick_prompt("旧的短介绍")
                self.assertEqual(quick, manager.build_enhanced_prompt("旧的短介绍", "device"))
                for text in (PROFILES[style], "AI 宠物", "小兰", "小林", "handle_exit_intent", "<context>"):
                    self.assertIn(text, quick)
                for text in ("旧的短介绍", "其他宠物", *(v for k,v in PROFILES.items() if k != style)):
                    self.assertNotIn(text, quick)

    def test_unconfigured_and_legacy_roles_keep_their_fallback(self):
        for roles in ("[]", "{", [{"id":"pet", "name":"小兰"}]):
            self.assertEqual("旧角色", role_prompt({"activeRole":"pet", "roles":roles}, "旧角色"))

    def test_tsundere_profile_uses_the_same_style_id_for_existing_roles(self):
        for style in ("witty", "机灵毒舌", "傲娇毒舌"):
            prompt = role_prompt({"activeRole": "pet", "roles": [{"id": "pet", "style": style}]}, "旧角色")
            self.assertIn("傲娇毒舌", prompt)
            self.assertIn(PROFILES["witty"], prompt)

    def test_tts_initialization_gets_its_voice_from_the_active_style(self):
        from core.transport.connection import ConnectionHandler

        for style, voice in (
            ("lively", "zh-CN-XiaoxiaoNeural"),
            ("calm", "zh-CN-XiaoyiNeural"),
            ("机灵毒舌", "zh-CN-YunxiaNeural"),
            (None, "zh-CN-XiaoxiaoNeural"),
        ):
            with self.subTest(style=style):
                legacy_voice = "zh-CN-YunxiNeural"
                conn = SimpleNamespace(config={"activeRole": "pet", "voice": legacy_voice,
                    "roles": json.dumps([{"id": "pet", "style": style, "voice": legacy_voice}])})
                tts = SimpleNamespace(voice=legacy_voice)
                with patch("core.transport.connection.initialize_tts", return_value=tts):
                    self.assertIs(ConnectionHandler._initialize_tts(conn), tts)
                self.assertEqual(voice, tts.voice)

    def test_every_spoken_scene_has_three_renderable_variants(self):
        values = dict(mode="音乐模式", notice="切换后会暂停计时。", track="《晴天》", order="随机播放",
                      volume="60%", when="今天下午3点", title="喝水", topic="旅行见闻")
        conn = SimpleNamespace(config={"activeRole": "pet", "roles": [{"id": "pet"}]})
        for scene, lines in VOICE_LINES.items():
            with self.subTest(scene=scene):
                self.assertEqual(lines.keys(), PROFILES.keys())
                rendered = set()
                for style in PROFILES:
                    conn.config["roles"][0]["style"] = style
                    rendered.add(voice_line(conn, scene, "原有播报", **values))
                self.assertEqual(len(rendered), 3)
        conn.config["roles"][0]["style"] = "机灵毒舌"
        self.assertEqual(voice_line(conn, "music.play", None, track="《晴天》"), "行，就放《晴天》。")
        conn.config["activeRole"] = "other"
        self.assertEqual(voice_line(conn, "music.play", "原有播报"), "原有播报")


class PetVoiceReloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_changing_style_updates_the_current_voice_without_reconnecting(self):
        from core.api.device_command_handler import DeviceCommandHandler

        conn = SimpleNamespace(config={"activeRole": "pet"}, logger=Mock(), stop_event=Event(),
            chat_lock=Lock(), client_is_speaking=False, tts=SimpleNamespace(voice="zh-CN-XiaoxiaoNeural"),
            pending_runtime_config={"activeRole": "pet", "voice": "zh-CN-YunxiNeural",
                "roles": [{"id": "pet", "style": "calm", "voice": "zh-CN-YunxiNeural"}]})
        await DeviceCommandHandler._apply_when_idle(SimpleNamespace(logger=Mock()), conn)
        self.assertEqual("applied", conn.runtime_config_status)
        self.assertEqual("zh-CN-XiaoyiNeural", conn.tts.voice)
