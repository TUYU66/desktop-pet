"""Visual feedback for the device display."""
import asyncio
import json
import logging
import sqlite3
import time


REPLY_FACE_GUIDANCE = (
    "LCD 会读取回复首字符的表情符号，符号不播报。按小兰这一轮实际的语气选择一个，"
    "例如庆祝用 🙂，玩笑好笑用 😆，温柔喜欢用 😍，俏皮用 😉，"
    "认真关切用 😔，疑惑用 🙄，好奇用 🤔，真正吃惊用 😲。"
    "普通回应直接输出正文即可。以自己的回应语气为准，引用他人的话时也不要模仿对方的情绪。"
    "如果用 direct_answer，把符号放在 response 正文开头。"
)


def supports_pet_display(conn):
    return (getattr(conn, "features", None) or {}).get("pet_display") is True


async def sync_pet_display(conn):
    if not supports_pet_display(conn):
        return
    workspace = getattr(getattr(conn, "server", None), "workspace_mode", None)
    if workspace is None:
        return
    now = time.monotonic()
    stage, checked = getattr(conn, "_pet_display_stage", (None, None))
    if checked is None or now - checked >= 30:
        from core.conversation.growth import stage_index

        try:
            stage = await asyncio.wait_for(asyncio.to_thread(stage_index, workspace.store.path), 1)
        except (sqlite3.Error, OSError, asyncio.TimeoutError):
            logging.getLogger(__name__).warning("读取 LCD 亲密度阶段失败")
        conn._pet_display_stage = stage, now

    state = (workspace.state["mode"], stage)
    if state == getattr(conn, "_pet_display_sent", None):
        return
    payload = {"type": "pet_display", "mode": state[0]}
    if stage is not None:
        payload["stage"] = stage
    try:
        await asyncio.wait_for(conn.websocket.send(json.dumps(payload)), 1)
    except Exception:
        return  # The next heartbeat retries the most recent state.
    conn._pet_display_sent = state


async def send_face(conn, emotion):
    try:
        await asyncio.wait_for(conn.websocket.send(json.dumps({
            'type': 'llm', 'emotion': emotion, 'session_id': conn.session_id,
        })), 1)
    except Exception:
        pass
