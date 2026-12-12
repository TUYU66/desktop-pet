"""Single-pet growth ledger. Each completed dialogue turn has one stable ID."""
from contextlib import closing
from contextvars import ContextVar
import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
from pathlib import Path
import sqlite3
import time
from uuid import uuid4


DAILY_LIMIT = 25
MAX_POINTS = 1000
STAGES = [dict(name=name, start=start) for name, start in
          (("初识", 0), ("浅识", 100), ("熟悉", 250), ("亲切", 450), ("默契", 650))]
FIRST_AWARD = 5
ROUND_GROUP, ROUND_AWARD = 5, 2
SONG_GROUP, SONG_AWARD, LISTEN_SECONDS = 3, 5, 60
STUDY_MINUTES, STUDY_AWARD = 20, 5
STUDY_MINIMUM_MS = STUDY_MINUTES * 60_000
ROUND_DAILY_LIMIT = 5
SONG_DAILY_LIMIT = 1
STUDY_DAILY_LIMIT = 1
REMINDER_AWARD = 1
BLUETOOTH_GROUP_MS = 60_000
BLUETOOTH_DAILY_LIMIT = 5
# ESP32 sends its heartbeat every five seconds.
BLUETOOTH_HEARTBEAT_GAP_MS = 12_000
BLUETOOTH_LIVE_SAMPLE_AGE_MS = 3_500


DATABASE = Path(__file__).resolve().parents[2] / "data" / "growth.sqlite3"
LOCAL_TIME = timezone(timedelta(hours=8))
user_dialogue = ContextVar("growth_user_dialogue", default=True)


def bind_turn(conn, web=False):
    if not user_dialogue.get():
        return
    record = getattr(conn, "web_chat_tracking", None) if web else None
    conn.growth_turn_id = "web:" + record.id if record else conn.sentence_id
    conn.growth_sentence = conn.sentence_id


async def save_completed(conn, turn_id):
    moment = datetime.now(LOCAL_TIME)
    try:
        await asyncio.to_thread(record_turn, turn_id, moment)
    except sqlite3.Error:
        conn.logger.bind(tag=__name__).exception("对话已完成，亲密度写入失败")


def _connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS turns (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, completed TEXT NOT NULL,
        award INTEGER NOT NULL, reason TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS turns_day ON turns(day)")
    db.execute("""CREATE TABLE IF NOT EXISTS study_awards (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, completed TEXT NOT NULL,
        award INTEGER NOT NULL, reason TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS study_durations (id TEXT PRIMARY KEY, elapsed_ms INTEGER NOT NULL)")
    db.execute("""CREATE VIEW IF NOT EXISTS growth_events AS
        SELECT *, rowid AS seq FROM turns UNION ALL SELECT *, rowid AS seq FROM study_awards""")
    db.execute("""CREATE TABLE IF NOT EXISTS music_listens (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, completed TEXT NOT NULL,
        award INTEGER NOT NULL, reason TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS music_listens_day ON music_listens(day)")
    db.execute("""CREATE VIEW IF NOT EXISTS all_growth_events AS
        SELECT * FROM growth_events UNION ALL SELECT *, rowid AS seq FROM music_listens""")
    db.execute("""CREATE TABLE IF NOT EXISTS reminder_awards (
        day TEXT PRIMARY KEY, completed TEXT NOT NULL, award INTEGER NOT NULL, reason TEXT NOT NULL)""")
    db.execute("""CREATE VIEW IF NOT EXISTS growth_ledger AS
        SELECT * FROM all_growth_events UNION ALL
        SELECT 'reminder:' || day, day, completed, award, reason, rowid AS seq FROM reminder_awards""")
    db.execute("""CREATE TABLE IF NOT EXISTS bluetooth_movement (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, completed TEXT NOT NULL,
        elapsed_ms INTEGER NOT NULL, award INTEGER NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS bluetooth_movement_day ON bluetooth_movement(day)")
    db.execute("""CREATE VIEW IF NOT EXISTS scored_growth_events AS
        SELECT * FROM growth_ledger UNION ALL
        SELECT 'bluetooth:' || id, day, completed, award, '蓝牙控制移动满 1 分钟', rowid
        FROM bluetooth_movement""")
    return db


def available_points(db, day):
    total, today = db.execute("""SELECT COALESCE(SUM(award),0),
        COALESCE(SUM(CASE WHEN day=? THEN award END),0) FROM scored_growth_events""", (day,)).fetchone()
    return max(0, min(DAILY_LIMIT - today, MAX_POINTS - total))


def qualifying_studies(db, day):
    count, = db.execute("""SELECT COUNT(*) FROM study_awards LEFT JOIN study_durations USING(id)
        WHERE day=? AND (elapsed_ms IS NULL OR elapsed_ms >= ?)""", (day, STUDY_MINIMUM_MS)).fetchone()
    return count


def record_turn(turn_id, now=None, path=DATABASE):
    moment = (now or datetime.now(LOCAL_TIME)).astimezone(LOCAL_TIME)
    day = moment.date().isoformat()
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM turns WHERE id=?", (turn_id,)).fetchone():
            return
        count, = db.execute(
            "SELECT COUNT(*) FROM turns WHERE day=?", (day,)
        ).fetchone()
        count += 1
        award, reason = 0, ""
        if count == 1:
            award, reason = FIRST_AWARD, "今日首次对话"
        elif count <= ROUND_GROUP * ROUND_DAILY_LIMIT and count % ROUND_GROUP == 0:
            award, reason = ROUND_AWARD, f"今日累计完成 {count} 轮对话"
        db.execute("INSERT INTO turns VALUES (?,?,?,?,?)", (
            turn_id, day, moment.isoformat(), min(award, available_points(db, day)), reason))


def record_listen(play_id, moment, path=DATABASE):
    moment = moment.astimezone(LOCAL_TIME)
    day = moment.date().isoformat()
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM music_listens WHERE id=?", (play_id,)).fetchone():
            return
        count, = db.execute("SELECT COUNT(*) FROM music_listens WHERE day=?", (day,)).fetchone()
        count += 1
        qualifies = count <= SONG_GROUP * SONG_DAILY_LIMIT and count % SONG_GROUP == 0
        award = min(SONG_AWARD, available_points(db, day)) if qualifies else 0
        db.execute("INSERT INTO music_listens VALUES (?,?,?,?,?)", (
            play_id, day, moment.isoformat(), award, f"今日一起听了 {count} 首歌"))


def record_reminder_awards(events, path=DATABASE):
    if not isinstance(events, list):
        raise ValueError("日程提醒加分响应无效")
    if not events:
        return
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        for event in events:
            if (not isinstance(event, dict) or not isinstance(event.get("day"), str)
                    or type(event.get("confirmedAt")) is not int or event["confirmedAt"] <= 0):
                raise ValueError("日程提醒加分回执无效")
            day = date.fromisoformat(event["day"]).isoformat()
            moment = datetime.fromtimestamp(event["confirmedAt"] / 1000, LOCAL_TIME)
            if db.execute("SELECT 1 FROM reminder_awards WHERE day=?", (day,)).fetchone():
                continue
            db.execute("INSERT INTO reminder_awards VALUES (?,?,?,?)", (
                day, moment.isoformat(), min(REMINDER_AWARD, available_points(db, day)), "及时确认当日首次日程提醒"))


def bluetooth_elapsed(db, day):
    elapsed, = db.execute(
        "SELECT COALESCE(SUM(elapsed_ms),0) FROM bluetooth_movement WHERE day=?",
        (day,),
    ).fetchone()
    return elapsed


def record_bluetooth_movement(sample_id, movement_ms, moment, path=DATABASE):
    day = moment.astimezone(LOCAL_TIME).date().isoformat()
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        before = bluetooth_elapsed(db, day)
        elapsed = min(movement_ms, BLUETOOTH_DAILY_LIMIT * BLUETOOTH_GROUP_MS - before)
        if elapsed <= 0:
            return
        completed = (before + elapsed) // BLUETOOTH_GROUP_MS - before // BLUETOOTH_GROUP_MS
        db.execute(
            "INSERT OR IGNORE INTO bluetooth_movement VALUES (?,?,?,?,?)",
            (sample_id, day, moment.isoformat(), elapsed, min(completed, available_points(db, day))),
        )


async def accept_bluetooth_movement(conn, report, *, active=None):
    devices = getattr(getattr(conn, "server", None), "device_handlers", {})
    if devices.get(getattr(conn, "device_id", None)) is not conn:
        return
    try:
        await observe_bluetooth_movement(conn, report, active=active)
    except (sqlite3.Error, OSError) as error:
        conn.logger.warning(f"蓝牙移动亲密度暂未结算: {error}")


async def observe_bluetooth_movement(conn, report, *, active=None):
    """Count measured movement deltas while heartbeats remain continuous."""
    sampled_at = time.monotonic_ns() // 1_000_000
    last_heartbeat = getattr(conn, "bluetooth_growth_heartbeat_ms", None)
    if active is None:
        conn.bluetooth_growth_heartbeat_ms = sampled_at
    else:
        conn.bluetooth_growth_active = active
    if last_heartbeat is None or sampled_at - last_heartbeat > BLUETOOTH_HEARTBEAT_GAP_MS:
        conn.bluetooth_growth_sample = None
        if active is not None:
            return
    if report is None:
        # The UART measurement can be missing while the WebSocket stays online.
        return
    counters = (report.get("uptimeMs"), report.get("movementMs")) if isinstance(report, dict) else ()
    if not counters or any(type(value) is not int or not 0 <= value <= 0xFFFFFFFF for value in counters):
        conn.bluetooth_growth_sample = None
        return
    uptime, movement = counters
    moment = datetime.now(LOCAL_TIME)
    previous = getattr(conn, "bluetooth_growth_sample", None)
    if previous is None:
        conn.bluetooth_growth_sample = (uptime, movement, sampled_at, moment.date(), uuid4().hex)
        return
    prev_uptime, prev_movement, prev_sampled_at, prev_day, epoch = previous
    elapsed, moved = uptime - prev_uptime, movement - prev_movement
    if -BLUETOOTH_HEARTBEAT_GAP_MS <= elapsed <= 0:
        # An old report cannot move the baseline backward. After a reboot,
        # the wall/uptime delta check below establishes a new baseline.
        return
    if elapsed > 0 and moved > elapsed:
        conn.bluetooth_growth_sample = None
        return
    received_elapsed = sampled_at - prev_sampled_at
    # Telemetry can arrive much later than the last sample despite regular
    # heartbeats. Validate the uptime delta and use the measured movement only.
    continuous = (
        elapsed > 0
        and received_elapsed > 0
        and abs(elapsed - received_elapsed) <= 2_000
        and moved >= 0
    )
    if not continuous:
        epoch = uuid4().hex
    elif moved and prev_day == moment.date():
        await asyncio.to_thread(record_bluetooth_movement, f"{epoch}:{uptime}", moved, moment)
    conn.bluetooth_growth_sample = (uptime, movement, sampled_at, moment.date(), epoch)


def _reminder_awards_since(path):
    with closing(_connect(path)) as db:
        last, = db.execute("SELECT MAX(day) FROM reminder_awards").fetchone()
    # A first round spanning midnight can be confirmed after the next day's award.
    return (date.fromisoformat(last) - timedelta(days=1)).isoformat() if last else "1970-01-01"


async def sync_reminder_awards(path=DATABASE):
    import httpx
    from core.reminders import client

    try:
        since = await asyncio.to_thread(_reminder_awards_since, path)
        events = await client.growth_awards(since)
        await asyncio.to_thread(record_reminder_awards, events, path)
    except (httpx.HTTPError, client.OperationRejected, ValueError, OverflowError, OSError, sqlite3.Error):
        logging.getLogger(__name__).debug("日程提醒加分暂未同步", exc_info=True)


async def run_reminder_awards():
    while True:
        await sync_reminder_awards()
        await asyncio.sleep(10)


def companion_activity(path=DATABASE):
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN")
        turns, = db.execute("SELECT COUNT(*) FROM turns").fetchone()
        songs, = db.execute("SELECT COUNT(*) FROM music_listens").fetchone()
        studies, elapsed_ms, without_duration = db.execute("""
            SELECT COUNT(*), COALESCE(SUM(elapsed_ms), 0), COUNT(*) - COUNT(elapsed_ms)
            FROM (
                SELECT id, elapsed_ms FROM study_durations WHERE elapsed_ms >= ?
                UNION ALL
                SELECT id, NULL FROM study_awards WHERE id NOT IN (SELECT id FROM study_durations)
            )
        """, (STUDY_MINIMUM_MS,)).fetchone()
    return dict(turns=turns, songs=songs, studies=studies, studyElapsedMs=elapsed_ms,
                studiesWithoutDuration=without_duration)


def task_progress(done, limit, detail=None):
    complete = done >= limit
    return f"已完成 {min(done, limit)} / {limit} 次", {
        "complete": complete,
        "detail": "今日已达上限" if complete else detail,
    }


def bluetooth_task_progress(movement):
    completed, remainder = divmod(movement, BLUETOOTH_GROUP_MS)
    return task_progress(completed, BLUETOOTH_DAILY_LIMIT,
                         f"本组 {remainder // 1000} / {BLUETOOTH_GROUP_MS // 1000} 秒")


def bluetooth_movement_progress(now=None, path=DATABASE):
    day = (now or datetime.now(LOCAL_TIME)).astimezone(LOCAL_TIME).date().isoformat()
    with closing(_connect(path)) as db:
        movement = bluetooth_elapsed(db, day)
    progress, quota = bluetooth_task_progress(movement)
    return {"day": day, "completed": movement // BLUETOOTH_GROUP_MS, "progress": progress, "quota": quota}


def bluetooth_movement_waiting(conn):
    if conn is None or not getattr(conn, "bluetooth_growth_active", False):
        return False
    sample = getattr(conn, "bluetooth_growth_sample", None)
    return sample is None or time.monotonic_ns() // 1_000_000 - sample[2] > BLUETOOTH_LIVE_SAMPLE_AGE_MS


def _stage_index(points):
    return max(i for i, stage in enumerate(STAGES) if points >= stage["start"])


def _total_points(db):
    points, = db.execute("SELECT COALESCE(SUM(award),0) FROM scored_growth_events").fetchone()
    return points


def stage_index(path=DATABASE):
    with closing(_connect(path)) as db:
        return _stage_index(_total_points(db))


def snapshot(now=None, path=DATABASE):
    day = (now or datetime.now(LOCAL_TIME)).astimezone(LOCAL_TIME).date().isoformat()
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN")
        points = _total_points(db)
        today, = db.execute("SELECT COALESCE(SUM(award),0) FROM scored_growth_events WHERE day=?", (day,)).fetchone()
        songs, = db.execute("SELECT COUNT(*) FROM music_listens WHERE day=?", (day,)).fetchone()
        rounds, = db.execute("SELECT COUNT(*) FROM turns WHERE day=?", (day,)).fetchone()
        studies = qualifying_studies(db, day)
        movement = bluetooth_elapsed(db, day)
        reminder_confirmed = db.execute("SELECT award FROM reminder_awards WHERE day=?", (day,)).fetchone()
        records = db.execute("""SELECT id, completed, reason, award FROM scored_growth_events WHERE award>0
            ORDER BY completed DESC, seq DESC LIMIT 10""").fetchall()
    tasks = [
        ("首次对话", f"每天首次完成一轮对话，加 {FIRST_AWARD} 点", "已完成" if rounds else "待完成"),
        ("来回对话", f"每 {ROUND_GROUP} 轮加 {ROUND_AWARD} 点，每天最多 {ROUND_DAILY_LIMIT} 次",
         *task_progress(rounds // ROUND_GROUP, ROUND_DAILY_LIMIT, f"本组 {rounds % ROUND_GROUP} / {ROUND_GROUP} 轮")),
        ("一起听歌", f"每首听满 {LISTEN_SECONDS} 秒，短歌完整播完也算。每 {SONG_GROUP} 首加 {SONG_AWARD} 点，每天最多 {SONG_DAILY_LIMIT} 次",
         *task_progress(songs // SONG_GROUP, SONG_DAILY_LIMIT, f"本组 {songs % SONG_GROUP} / {SONG_GROUP} 首")),
        ("专注陪伴", f"单段满 {STUDY_MINUTES} 分钟并确认完成，加 {STUDY_AWARD} 点，每天最多 {STUDY_DAILY_LIMIT} 次",
         *task_progress(studies, STUDY_DAILY_LIMIT)),
        ("确认日程提醒", f"每天第一次日程响铃，首轮 45 秒内确认加 {REMINDER_AWARD} 点",
         "已加分" if reminder_confirmed and reminder_confirmed[0] else "已确认" if reminder_confirmed else "今日未加分"),
        ("蓝牙控制移动", f"累计有效移动每满 1 分钟加 1 点，每天最多 {BLUETOOTH_DAILY_LIMIT} 次",
         *bluetooth_task_progress(movement)),
    ]
    return {"maxPoints": MAX_POINTS, "dailyLimit": DAILY_LIMIT, "stages": STAGES,
            "stageIndex": _stage_index(points), "tasks": tasks,
            "points": points, "todayPoints": today, "rounds": rounds, "studies": studies, "songs": songs,
            "records": [dict(id=i, time=t, reason=r.replace("学习陪伴", "专注陪伴", 1) if r.startswith("学习陪伴") else r, points=a)
                        for i, t, r, a in records]}
