import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from core.conversation.growth import LOCAL_TIME, record_turn
from core.conversation.workspace_mode import WorkspaceMode
from core.device.face import sync_pet_display
from core.utils.textUtils import get_emotion


class PetDisplayTests(IsolatedAsyncioTestCase):
    async def test_mode_push_and_stage_refresh(self):
        with TemporaryDirectory() as directory:
            devices = {}
            workspace = WorkspaceMode(devices, Path(directory) / "mode.json")
            send = AsyncMock()
            conn = SimpleNamespace(features={"pet_display": True}, websocket=SimpleNamespace(send=send),
                                   server=SimpleNamespace(workspace_mode=workspace))
            await workspace.device_connected("pet", conn, "0123456789abcdef")
            await sync_pet_display(conn)
            self.assertEqual(json.loads(send.await_args.args[0]),
                             {"type": "pet_display", "mode": "standard", "stage": 0})
            await sync_pet_display(conn)
            self.assertEqual(send.await_count, 1)

            await workspace.select("chat")
            self.assertEqual(json.loads(send.await_args.args[0]),
                             {"type": "pet_display", "mode": "chat", "stage": 0})
            first = datetime(2026, 1, 1, tzinfo=LOCAL_TIME)
            for offset in range(20):
                record_turn(str(offset), first + timedelta(days=offset), workspace.store.path)
            conn._pet_display_stage = 0, float("-inf")
            await sync_pet_display(conn)
            self.assertEqual(json.loads(send.await_args.args[0]),
                             {"type": "pet_display", "mode": "chat", "stage": 1})

            await workspace.device_connected("pet", conn, "fedcba9876543210")
            await sync_pet_display(conn)
            self.assertEqual(json.loads(send.await_args.args[0]),
                             {"type": "pet_display", "mode": "standard", "stage": 1})

    async def test_mode_hint_is_opt_in_and_retries_failed_send(self):
        with TemporaryDirectory() as directory:
            workspace = WorkspaceMode({}, Path(directory) / "mode.json")
            send = AsyncMock(side_effect=[OSError("send failed"), None])
            conn = SimpleNamespace(features={}, websocket=SimpleNamespace(send=send),
                                   server=SimpleNamespace(workspace_mode=workspace))
            await sync_pet_display(conn)
            send.assert_not_awaited()
            conn.features["pet_display"] = True
            await sync_pet_display(conn)
            await sync_pet_display(conn)
            await sync_pet_display(conn)
            self.assertEqual(send.await_count, 2)

    async def test_skips_stale_reply_face(self):
        send = AsyncMock()
        conn = SimpleNamespace(session_id="session", sentence_id="new", client_abort=False,
                               websocket=SimpleNamespace(send=send))
        await get_emotion(conn, "🙂", sentence_id="old")
        send.assert_not_awaited()
        await get_emotion(conn, "😔", sentence_id="new")
        self.assertEqual(json.loads(send.await_args.args[0])["emotion"], "sad")
        conn.client_abort = True
        await get_emotion(conn, "🙂", sentence_id="new")
        self.assertEqual(send.await_count, 1)
