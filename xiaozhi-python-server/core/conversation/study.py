"""Persist the pet's mode, focus timer and reward in one transaction."""
import json
from contextlib import closing
from datetime import datetime, timedelta
from uuid import uuid4

from .growth import (
    LOCAL_TIME, STUDY_MINIMUM_MS, STUDY_MINUTES, STUDY_AWARD, STUDY_DAILY_LIMIT,
    _connect, available_points, qualifying_studies,
)


RESUME_WINDOW_MS = 60_000
RESUMABLE_STATUSES = ("away-paused", "away-running")
TIMER_ACTIONS = ("start", "pause", "resume", "finish", "restart")


def new_session(at, day, status="running"):
    return dict(id=uuid4().hex, day=day, status=status, elapsed=0, since=at, award=0)


def elapsed(session, at):
    active = max(0, at - session["since"]) if session["status"] == "running" else 0
    return session["elapsed"] + active


class StudyStore:
    def __init__(self, path, initial):
        self.path = path
        with closing(_connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS workspace (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), mode TEXT, revision INTEGER, session TEXT)""")
            db.execute("INSERT OR IGNORE INTO workspace VALUES (1,?,?,NULL)",
                       (initial["mode"], initial["revision"]))
            db.execute("CREATE TABLE IF NOT EXISTS study_preferences (id INTEGER PRIMARY KEY, break_minutes INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO study_preferences VALUES (1,0)")
            db.execute("CREATE TABLE IF NOT EXISTS pet_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def chat_topic(self, revision, title=None):
        with closing(_connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM pet_settings WHERE key='chat_topic'").fetchone()
            topic = json.loads(row[0]) if row else None
            if topic and topic["revision"] != revision:
                topic = None
            if title:
                topic = dict(title=title, revision=revision, since=topic["since"] if topic else int(datetime.now(LOCAL_TIME).timestamp()*1000))
                db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('chat_topic',?)", (json.dumps(topic),))
            return topic

    def chat_auto_topic(self, enabled=None):
        with closing(_connect(self.path)) as db, db:
            if enabled is not None:
                db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('chat_auto_topic',?)", ("1" if enabled else "0",))
                return enabled
            row = db.execute("SELECT value FROM pet_settings WHERE key='chat_auto_topic'").fetchone()
            return row is not None and row[0] == "1"

    def update(self, target=None, action=None, session_id=None, now=None, break_minutes=None, notified=None, boot_id=None, playlist=None, reminder_text=None, playback_mode=None, *, device_online=True, recover_running=False, initial_chat_title=None, chat_action=None, chat_input_at=None):
        if not device_online and action in TIMER_ACTIONS:
            raise ValueError("请先连接设备，再操作专注计时。")
        with closing(_connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            moment = (now or datetime.now(LOCAL_TIME)).astimezone(LOCAL_TIME)
            at = int(moment.timestamp() * 1000)
            day = moment.date().isoformat()
            mode, revision, raw = db.execute("SELECT mode,revision,session FROM workspace").fetchone()
            session = json.loads(raw) if raw else None
            settings = dict(db.execute("SELECT key,value FROM pet_settings"))
            chat_away = json.loads(settings.get("chat_away", "null"))
            if chat_away and at >= chat_away[0] + RESUME_WINDOW_MS:
                chat_away = None
            if boot_id and settings.get("boot") != boot_id:
                db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('boot',?)", (boot_id,))
                mode, revision, session = "standard", revision + 1, None
                db.execute("UPDATE workspace SET mode=?,revision=?,session=NULL", (mode,revision))
                db.execute("DELETE FROM pet_settings WHERE key='chat_away'")
                chat_away = None
            minutes, = db.execute("SELECT break_minutes FROM study_preferences WHERE id=1").fetchone()
            if session and session["day"] != day:
                if mode == "study" and session["status"] in ("running", "paused"):
                    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
                    session = new_session(int(midnight.timestamp()*1000), day, session["status"])
                else:
                    session = None if mode != "study" else new_session(at, day, "ready" if session["status"] == "ready" else "ended")
            if session and mode != "study" and at >= session["since"] + RESUME_WINDOW_MS:
                session = None
            if mode == "study" and session is None:
                session = new_session(at, day, "ready")
            if session and session["status"] == "running" and not device_online:
                # After a service restart there is no reliable endpoint for the last running span.
                duration = session["elapsed"] if recover_running else elapsed(session, at)
                session.update(status="paused", elapsed=duration, since=at)
            if target and target != mode:
                if mode == "chat" and settings.get("chat_entered_at") != "0":
                    chat_away = [at, revision]
                    db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('chat_away',?)", (json.dumps(chat_away),))
                if mode == "study" and session["status"] != "ended":
                    status = "away-ready" if session["status"] == "ready" else "away-paused"
                    session.update(elapsed=elapsed(session, at), since=at, status=status)
                elif target == "study":
                    if session and session["status"] in RESUMABLE_STATUSES:
                        session.update(status="paused", since=at)
                    elif session and session["status"] == "away-ready":
                        session.update(status="ready", since=at)
                    else:
                        session = new_session(at, day, "ready")
                mode, revision = target, revision + 1
                if mode == "chat":
                    gaps = []
                    topic = None
                    if chat_away:
                        left_at, previous_revision = chat_away
                        gaps = json.loads(settings.get("chat_gaps", "[]"))
                        gaps.append([left_at, at])
                        previous_topic = json.loads(settings.get("chat_topic", "null"))
                        if previous_topic and previous_topic["revision"] == previous_revision:
                            topic = dict(previous_topic, revision=revision)
                    elif initial_chat_title:
                        topic = dict(title=initial_chat_title, revision=revision, since=at)
                    started = settings.get("chat_entered_at", str(at)) if chat_away else str(at)
                    settings.update(chat_entered_at=started, chat_gaps=json.dumps(gaps), chat_topic=json.dumps(topic))
                    db.executemany("INSERT OR REPLACE INTO pet_settings VALUES (?,?)",
                                   [(key, settings[key]) for key in ("chat_entered_at", "chat_gaps", "chat_topic")])
                    db.execute("DELETE FROM pet_settings WHERE key='chat_away'")
                    chat_away = None
            if chat_action:
                if mode != "chat":
                    raise ValueError("请先进入闲聊模式")
                idle = settings.get("chat_entered_at") == "0"
                if (chat_action == "end" and not idle) or (chat_action == "start" and idle):
                    revision += 1
                    if chat_action == "end":
                        settings["chat_ended_at"] = str(at)
                        started, topic = 0, None
                    else:
                        ended = int(settings.get("chat_ended_at", "0"))
                        started = max(ended, min(chat_input_at, at)) if chat_input_at is not None else at
                        topic = (dict(title=initial_chat_title, revision=revision, since=started)
                                 if initial_chat_title else None)
                    settings.update(chat_entered_at=str(started), chat_gaps="[]", chat_topic=json.dumps(topic))
                    keys = ("chat_entered_at", "chat_gaps", "chat_topic", "chat_ended_at")
                    db.executemany("INSERT OR REPLACE INTO pet_settings VALUES (?,?)",
                                   [(key, settings[key]) for key in keys if key in settings])
            if action is not None:
                if mode != "study" or (session_id is not None and session_id != session["id"]):
                    raise ValueError("专注状态已变化，请查看当前计时")
                status = session["status"]
                if action == "light_playlist":
                    if playlist != "local" and not (isinstance(playlist, str) and playlist.isascii() and playlist.isdigit() and len(playlist) <= 24):
                        raise ValueError("请选择有效的轻音乐歌单")
                    db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('playlist',?)", (playlist,))
                    settings["playlist"] = playlist
                elif action == "playback_mode":
                    if not playlist or playlist != settings.get("playlist") or playback_mode not in ("sequence", "single", "shuffle"):
                        raise ValueError("歌单或播放顺序已变化，请刷新")
                    key = "playlist_mode:" + playlist
                    db.execute("INSERT OR REPLACE INTO pet_settings VALUES (?,?)", (key, playback_mode))
                    settings[key] = playback_mode
                elif action == "break_interval":
                    if type(break_minutes) is not int or not 0 <= break_minutes <= 1440:
                        raise ValueError("循环提醒间隔需为 1 至 1440 分钟，0 表示关闭")
                    if reminder_text is not None:
                        if not isinstance(reminder_text, str) or not 1 <= len(reminder_text.strip()) <= 120:
                            raise ValueError("请填写 1 至 120 字的提醒内容")
                        settings["reminder_text"] = reminder_text.strip()
                        db.execute("INSERT OR REPLACE INTO pet_settings VALUES ('reminder_text',?)", (reminder_text.strip(),))
                    if minutes != break_minutes:
                        minutes = break_minutes
                        db.execute("UPDATE study_preferences SET break_minutes=? WHERE id=1", (minutes,))
                        session.update(breakOrigin=elapsed(session, at), breakNotified=0, lastReminderAt=0)
                elif action == "start" and status == "ready":
                    session.update(status="running", since=at)
                elif action in ("start", "restart") and status == "ended":
                    session = new_session(at, day)
                elif action == "pause" and status == "running":
                    session.update(elapsed=elapsed(session, at), since=at, status="paused")
                elif action == "resume" and status == "paused":
                    session.update(since=at, status="running")
                elif action == "finish" and status in ("running", "paused"):
                    duration = elapsed(session, at)
                    if duration >= STUDY_MINIMUM_MS:
                        db.execute("INSERT INTO study_durations VALUES (?,?)", (session["id"], duration))
                        if qualifying_studies(db, day) < STUDY_DAILY_LIMIT:
                            session["award"] = min(STUDY_AWARD, available_points(db, day))
                        db.execute("INSERT INTO study_awards VALUES (?,?,?,?,?)", (
                            session["id"], day, moment.isoformat(), session["award"], f"专注陪伴满 {STUDY_MINUTES} 分钟"))
                    session.update(elapsed=duration, since=at, status="ended")
                elif (action, status) not in (("start","running"), ("finish","ended"), ("pause","paused"), ("resume","running")):
                    raise ValueError("当前专注状态无法执行此操作")
            if notified and session and session["id"] == session_id:
                session["breakNotified"] = notified
                session["lastReminderAt"] = at
                session["lastReminderText"] = settings.get("reminder_text", "起来休息一下吧。")
            encoded = json.dumps(session) if session else None
            if encoded != raw or target or chat_action:
                db.execute("UPDATE workspace SET mode=?,revision=?,session=?", (mode, revision, encoded))
            public = None if mode != "study" else dict(id=session["id"], status=session["status"],
                            elapsedMs=elapsed(session, at), award=session["award"], breakMinutes=minutes,
                            breakOrigin=session.get("breakOrigin", 0), breakNotified=session.get("breakNotified", 0))
            if public is not None:
                since = (moment.date() - timedelta(days=6)).isoformat()
                public.update(studyMinutes=STUDY_MINUTES, qualifies=public["elapsedMs"] >= STUDY_MINIMUM_MS,
                              recentReminder=(session.get("lastReminderText") if session["status"] == "running" and
                                              0 <= at - session.get("lastReminderAt", 0) < 30_000 else None),
                              playbackMode=settings.get("playlist_mode:" + settings.get("playlist", ""), "sequence"))
                public["history"] = [dict(completed=t, elapsedMs=ms) for t, ms in db.execute(
                    """SELECT completed,elapsed_ms FROM study_awards LEFT JOIN study_durations USING(id)
                    WHERE day BETWEEN ? AND ? ORDER BY completed DESC""", (since, day))]
                public["reminderText"] = settings.get("reminder_text", "起来休息一下吧。")
                public["lightPlaylist"] = settings.get("playlist", "")
            state = {"mode": mode, "revision": revision}
            if mode == "chat":
                entered = settings.get("chat_entered_at")
                if entered is None:
                    topic = json.loads(settings.get("chat_topic", "null"))
                    entered = str(topic["since"] if topic and topic["revision"] == revision else at)
                    db.execute("INSERT INTO pet_settings VALUES ('chat_entered_at',?)", (entered,))
                state["chatSince"] = int(entered)
                state["chatGaps"] = json.loads(settings.get("chat_gaps", "[]"))
                topic = json.loads(settings.get("chat_topic", "null"))
                if topic and topic["revision"] == revision:
                    state["topic"] = topic
            elif chat_away:
                state["chatResumeUntil"] = chat_away[0] + RESUME_WINDOW_MS
            if session and session["status"] in RESUMABLE_STATUSES:
                tomorrow = moment.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
                state["studyResumeUntil"] = min(session["since"] + RESUME_WINDOW_MS, int(tomorrow.timestamp() * 1000))
            return state, public
