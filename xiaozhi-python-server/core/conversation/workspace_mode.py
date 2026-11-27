"""One server-owned work mode for the pet, shared by web and voice."""
import asyncio
import json
import logging
import time
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from .growth import LOCAL_TIME
from .study import StudyStore
from .feedback import ServiceReceipt
from .personality import voice_line


LABELS = {"standard": "标准模式", "study": "专注模式", "music": "音乐模式", "chat": "闲聊模式"}
SWITCH_PROMPTS = {
    "standard": "已切换到标准模式，有事就叫我吧。",
    "study": "已切换到专注模式。准备好了就说“开始专注”。",
    "music": "已切换到音乐模式，让我们一起听歌吧",
    "chat": "已切换到闲聊模式，我们聊会儿天吧。",
}
MODE_NAMES = {"标准": "standard", "专注": "study", "学习": "study", "工作": "study", "学习工作": "study",
              "音乐": "music", "闲聊": "chat"}
STUDY_WAKE_PROMPT = "我在。要计时、设提醒，还是放点轻音乐？"
MUSIC_IDLE_WAKE_PROMPT = "我在。想找首歌，还是放个歌单？"
STUDY_FOCUS_PROMPT = "咱们先专注吧。想聊天的话，可以说“切换到标准模式”。"
STUDY_RESUME_PROMPT = "回到专注模式了，计时还暂停着。准备好了就说“继续专注”。"
STUDY_EXIT_CANCEL_PROMPT = "好，留在专注模式。"
MUSIC_SCOPE_PROMPT = "现在是音乐模式。想聊天，可以说切回标准模式。"
STUDY_SWITCH_ACCEPT = ("好", "好的", "可以", "确定", "确定切换", "确认", "确认切换", "切吧", "是",
                       "我确定", "我确认", "好的确定", "好确定", "嗯确定")
STUDY_SWITCH_CANCEL = ("不", "取消", "不用", "不要", "算了", "取消切换", "不用切了", "不切了")


def study_exit_notice(status):
    return {"running": "切换后会暂停计时", "paused": "专注计时已暂停"}.get(status, "")


class StudyExitRequired(ValueError):
    def __init__(self, session_id, revision, target, status, conn=None):
        self.confirmation = {"sessionId": session_id, "revision": revision, "target": target}
        mode = LABELS[target]
        fallback = f"{study_exit_notice(status)}，确定要切到{mode}吗？"
        super().__init__(voice_line(conn, f"study.exit_{status}", fallback, mode=mode))


class ControlRejected(str):
    """Spoken feedback for a command the server could not apply."""


def current_mode(conn):
    workspace = getattr(getattr(conn, "server", None), "workspace_mode", None)
    return workspace.state["mode"] if workspace else "standard"


def wake_greeting(conn, *, playing=False, general_default="我在，你说。"):
    mode = current_mode(conn)
    if mode == "study":
        return voice_line(conn, "wake.study", STUDY_WAKE_PROMPT)
    if playing:
        return voice_line(conn, "wake.music_playing", "想暂停、继续播放，还是切换歌曲？")
    if mode == "music":
        return voice_line(conn, "wake.music_idle", MUSIC_IDLE_WAKE_PROMPT)
    return voice_line(conn, "wake.general", general_default)


def wake_word(conn, text):
    from core.utils.util import remove_punctuation_and_length
    _, phrase = remove_punctuation_and_length(text)
    words = conn.config.get("wakeup_words") or ()
    if phrase and (phrase in words or phrase in ("你好小智", conn.config.get("customWakeWord"))):
        return phrase


def without_wake_prefix(conn, text):
    configured = getattr(conn, "config", {}).get("customWakeWord") or ""
    return text.strip().removeprefix(configured).lstrip(" ，,")


async def select_for_music_command(conn, action):
    workspace = getattr(getattr(conn, "server", None), "workspace_mode", None)
    if workspace and action in ("play", "resume", "next", "previous"):
        if workspace.state["mode"] in ("standard", "chat"):
            await workspace.select("music")


def spoken_mode(text, wake_word=""):
    phrase = re.sub(r"[\s，,。！？!?／/]", "", text)
    if wake_word:
        phrase = phrase.removeprefix(wake_word)
    match = re.fullmatch(r"(?:请|帮我|请帮我)?(?:切换(?:一下)?(?:回到|[到为成回])?|切到|切回(?:到)?|进入|回到|开启|打开)"
                         r"(标准|专注|学习工作|学习|工作|音乐|闲聊)模式(?:吧|一下)?", phrase)
    return MODE_NAMES[match[1]] if match else None


class WorkspaceMode:
    def __init__(self, devices, path=None):
        self.devices = devices
        self.path = path or Path(__file__).resolve().parents[2] / "data" / "workspace-mode.json"
        self.lock = asyncio.Lock()
        self.study_changed = asyncio.Event()
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.state = {"mode": "standard", "revision": 0}
        if self.state["mode"] not in LABELS or type(self.state["revision"]) is not int:
            raise ValueError("模式记录格式错误")

        self.store = StudyStore(self.path.with_name("growth.sqlite3"), self.state)
        self.state, _ = self.store.update(device_online=False, recover_running=True)
        self.topic = self.store.chat_topic(self.state["revision"])

    def snapshot(self):
        now = time.time_ns() // 1_000_000
        deadline = self.state.get("studyResumeUntil", 0)
        return dict(self.state, serverNow=now, studyResumeUntil=deadline if deadline > now else None,
                    topic=self.topic if self.state["mode"] == "chat" else None)

    async def choose_topic(self, title):
        async with self.lock:
            if self.state["mode"] != "chat":
                raise ValueError("请先进入闲聊模式")
            self.topic = await asyncio.to_thread(self.store.chat_topic, self.state["revision"], title)

    @staticmethod
    def _connection_open(conn):
        stopped = getattr(conn, "stop_event", None)
        socket = getattr(conn, "websocket", None)
        state = getattr(socket, "state", None)
        return (
            not getattr(conn, "_closing", False)
            and (stopped is None or not stopped.is_set())
            and getattr(socket, "closed", False) is not True
            and getattr(state, "name", "OPEN") == "OPEN"
        )

    def device_online(self):
        return any(self._connection_open(conn) for conn in self.devices.values())

    async def device_connected(self, device_id, conn, boot_id):
        # Firmware with Boot-Id keeps it across a network reconnect. For an older
        # device, a new hello is the first available indication of a startup.
        if not isinstance(boot_id, str) or not re.fullmatch(r"[0-9a-f]{16}", boot_id):
            boot_id = "legacy:" + uuid4().hex
        async with self.lock:
            if not self._connection_open(conn):
                return
            revision = self.state["revision"]
            self.state, _ = await asyncio.to_thread(
                self.store.update, boot_id=boot_id, device_online=self.device_online(),
            )
            if self.state["revision"] != revision:
                self.topic = None
            if self._connection_open(conn):
                self.devices[device_id] = conn
            self.study_changed.set()

    async def device_disconnected(self, device_id, conn):
        if self.devices.get(device_id) is not conn:
            return
        self.devices.pop(device_id)
        observed = datetime.now(LOCAL_TIME)
        if self.device_online():
            return
        async with self.lock:
            if self.state["mode"] == "study":
                await asyncio.to_thread(self.store.update, device_online=False, now=observed)
            self.study_changed.set()

    async def study(self, action=None, session_id=None, break_minutes=None, playlist=None, reminder_text=None, playback_mode=None):
        async with self.lock:
            online = self.device_online()
            _, session = await asyncio.to_thread(
                self.store.update, action=action, session_id=session_id, break_minutes=break_minutes,
                playlist=playlist, reminder_text=reminder_text, playback_mode=playback_mode,
                device_online=online, now=datetime.now(LOCAL_TIME),
            )
            if session is not None:
                session["deviceConnected"] = online and self.device_online()
            if action == "playback_mode":
                for conn in list(self.devices.values()):
                    player = getattr(conn, "local_music", None)
                    if player and ("local" if player.source == "local" else player.online_playlist_id) == playlist:
                        await player.command("mode", mode=playback_mode, source=player.source)
            if action == "light_playlist":
                for conn in list(self.devices.values()):
                    player = getattr(conn, "local_music", None)
                    if player and (player.preparing or (player.state in ("playing", "loading") and
                            ("local" if player.source == "local" else player.online_playlist_id) != playlist)):
                        await player.command("pause")
            if action:
                self.study_changed.set()
            return session

    async def run_break_reminders(self):
        while True:
            self.study_changed.clear()
            delay = 60
            try:
                if self.state["mode"] == "study":
                    async with self.lock:
                        _, session = await asyncio.to_thread(self.store.update, device_online=self.device_online())
                        if session and session["status"] == "running" and session["breakMinutes"]:
                            interval = session["breakMinutes"] * 60000
                            count, remainder = divmod(session["elapsedMs"] - session["breakOrigin"], interval)
                            delay = min(60, (interval - remainder) / 1000)
                            if count > session["breakNotified"]:
                                delay = 3
                                for conn in list(self.devices.values()):
                                    if (not self._connection_open(conn) or not getattr(conn, "tts", None) or conn.client_is_speaking
                                            or not getattr(conn, "standby", False) or conn.chat_lock.locked()
                                            or getattr(conn, "client_have_voice", False)):
                                        continue
                                    from .feedback import say
                                    await say(conn, session["reminderText"], count_turn=False)
                                    await asyncio.to_thread(self.store.update, session_id=session["id"], notified=count)
                                    break
            except Exception:
                logging.getLogger(__name__).exception("专注循环提醒发送失败")
                delay = 5
            try:
                await asyncio.wait_for(self.study_changed.wait(), delay)
            except asyncio.TimeoutError:
                pass

    async def select(self, mode, *, announce=False, confirmation=None):
        state, _ = await self._switch(mode, announce, confirmation)
        return state

    async def _switch(self, mode, announce, confirmation, conn=None):
        if not isinstance(mode, str) or mode not in LABELS:
            raise ValueError("请选择有效的模式")
        async with self.lock:
            if confirmation is not None and (not isinstance(confirmation, dict) or self.state["mode"] != "study"
                    or confirmation.get("revision") != self.state["revision"] or confirmation.get("target") != mode):
                raise ValueError("模式已变化，请重新选择")
            if self.state["mode"] == mode:
                return self.state, None
            if self.state["mode"] == "study":
                _, session = await asyncio.to_thread(self.store.update, device_online=self.device_online())
                if confirmation is not None and confirmation.get("sessionId") != session["id"]:
                    raise ValueError("专注会话已变化，请重新选择")
                if session["status"] in ("running", "paused") and confirmation is None:
                    source = conn if conn is not None else next(iter(self.devices.values()), None)
                    raise StudyExitRequired(session["id"], self.state["revision"], mode, session["status"], source)
            if self.state["mode"] in ("music", "study"):
                for conn in list(self.devices.values()):
                    player = getattr(conn, "local_music", None)
                    if player and (player.state in ("loading", "playing") or player.preparing):
                        await player.command("pause")
            state, session = await asyncio.to_thread(self.store.update, target=mode, device_online=self.device_online())
            self.state = state
            self.topic = None
            self.study_changed.set()
            scene, fallback = f"switch.{mode}", SWITCH_PROMPTS[mode]
            if mode == "study" and session["status"] == "paused":
                scene, fallback = "study.return", STUDY_RESUME_PROMPT
            if announce:
                from .feedback import say
                for device in list(self.devices.values()):
                    if getattr(device, "tts", None) and not device.client_is_speaking:
                        try:
                            await say(device, ServiceReceipt(voice_line(device, scene, fallback)), count_turn=False)
                        except Exception:
                            logging.getLogger(__name__).exception("模式已保存，设备提示音发送失败")
                        break
            return state, voice_line(conn, scene, fallback)

    async def switch_reply(self, mode, *, confirmation=None, conn=None):
        _, prompt = await self._switch(mode, False, confirmation, conn)
        label = LABELS[mode]
        return prompt or voice_line(conn, "switch.already", f"现在已经是{label}了。", mode=label)


def spoken_study(text, wake_word=""):
    phrase = re.sub(r"[\s，,。！？!?]", "", text).removeprefix(wake_word)
    match = re.fullmatch(r"(?:请|帮我)?(开始|暂停|继续|确认完成|完成|结束|重新开始)(?:本次)?(?:学习|工作|专注)(?:计时)?(?:吧)?", phrase)
    return {"开始":"start", "暂停":"pause", "继续":"resume", "重新开始":"restart"}.get(match[1], "finish") if match else None


async def route_input(conn, text, *, web=False):
    workspace = getattr(getattr(conn, "server", None), "workspace_mode", None)
    if workspace is None:
        return None
    mode = workspace.state["mode"]
    if not web and wake_word(conn, text):
        greeting = wake_greeting(conn, general_default=None)
        if greeting:
            return greeting
    if mode == "chat" and text.strip().startswith(("聊天主题：", "聊天主题:")):
        title = text.strip()[5:].strip()
        if not title or len(title) > 60 or len(title.splitlines()) != 1:
            return ControlRejected("请输入 1 到 60 字的单行话题。")
        await workspace.choose_topic(title)
        return None
    from core.music.conversation import parse_mode_control, valid_study_song_offer, STUDY_SONG_ACCEPT
    phrase = without_wake_prefix(conn, text)
    reply = re.sub(r"[\s，,。！!]", "", phrase)
    song_reply = valid_study_song_offer(conn) and reply in (*STUDY_SONG_ACCEPT, *STUDY_SWITCH_CANCEL)
    if not song_reply:
        conn.study_song_offer = None
    target = spoken_mode(phrase)
    pending = getattr(conn, "study_exit_pending", None)
    conn.study_exit_pending = None
    confirmation = None
    if (pending and pending[0] == getattr(conn, "session_id", None) and time.monotonic() < pending[1]
            and mode == "study" and pending[2]["revision"] == workspace.state["revision"]):
        if reply in STUDY_SWITCH_ACCEPT:
            confirmation = pending[2]
            target = confirmation["target"]
        elif reply in STUDY_SWITCH_CANCEL:
            return ServiceReceipt(voice_line(conn, "study.exit_cancel", STUDY_EXIT_CANCEL_PROMPT))
    if target:
        try:
            return ServiceReceipt(await workspace.switch_reply(target, confirmation=confirmation, conn=conn))
        except StudyExitRequired as required:
            conn.study_exit_pending = (getattr(conn, "session_id", None), time.monotonic() + 60, required.confirmation)
            return str(required)
        except ValueError as error:
            return ControlRejected(str(error))
    action = spoken_study(phrase)
    if action and mode == "study":
        try:
            await workspace.study(action)
        except ValueError as error:
            return ControlRejected(str(error))
        fallback = {
            "start": "开始计时了。",
            "pause": "计时已暂停。",
            "resume": "接着计时了。",
            "restart": "新一段专注开始计时了。",
            "finish": "这次专注结束了。",
        }[action]
        return ServiceReceipt(voice_line(conn, f"study.{action}", fallback))
    if song_reply:
        return None
    command = parse_mode_control(conn, text)
    if command:
        try:
            await select_for_music_command(conn, command[0])
        except ValueError as error:
            return ControlRejected(str(error))
        return None
    if mode == "music":
        return ControlRejected(MUSIC_SCOPE_PROMPT)
    if mode != "study":
        return None

    from core.reminders.conversation import scoped_request
    if scoped_request(conn, phrase):
        return None
    return voice_line(conn, "study.scope", STUDY_FOCUS_PROMPT)
