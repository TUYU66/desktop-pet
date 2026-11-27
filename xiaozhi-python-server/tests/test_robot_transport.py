import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from core.api.ota_handler import OTAHandler
from core.handle.sendAudioHandle import _do_send_audio
from core.handle.textMessageHandlerRegistry import TextMessageHandlerRegistry


class RobotTransportTest(unittest.IsolatedAsyncioTestCase):
    def handler(self):
        config = {
            "server": {
                "auth_key": "offline-test-secret",
                "auth": {"enabled": True},
                "port": 8001,
                "http_port": 8004,
                "websocket": "ws://robot.test:8001/xiaozhi/v1/",
                "ota_download_base_url": "https://robot.test/pet/",
                "mqtt_gateway": "unused-old-setting",
            }
        }
        handler = OTAHandler(config)
        handler.logger = Mock()
        return handler

    async def response(self, handler):
        request = NS(
            method="POST",
            headers={"device-id": "test-device", "client-id": "test-client"},
            text=AsyncMock(
                return_value=json.dumps(
                    {
                        "board": {"type": "bread-compact-wifi-lcd"},
                        "application": {"version": "1.0.0"},
                    }
                )
            ),
        )
        with (
            patch("core.api.ota_handler.get_local_ip", return_value="127.0.0.1"),
            patch.object(handler, "_refresh_bin_cache_if_needed"),
        ):
            response = await handler.handle_post(request)
        return json.loads(response.text)

    async def test_ota_returns_authenticated_websocket_despite_stale_gateway_setting(self):
        handler = self.handler()
        result = await self.response(handler)
        self.assertEqual("ws://robot.test:8001/xiaozhi/v1/", result["websocket"]["url"])
        self.assertNotIn("mqtt", result)
        self.assertTrue(
            handler.auth.verify_token(result["websocket"]["token"], "test-client", "test-device")
        )

    async def test_firmware_download_uses_the_configured_ota_base_url(self):
        handler = self.handler()
        handler._bin_cache["files_by_model"] = {
            "bread-compact-wifi-lcd": [("1.1.0", "robot_1.1.0.bin")]
        }
        result = await self.response(handler)
        self.assertEqual(
            {
                "version": "1.1.0",
                "url": "https://robot.test/pet/xiaozhi/ota/download/robot_1.1.0.bin",
            },
            result["firmware"],
        )

    async def test_firmware_download_uses_the_http_port_when_no_base_url_is_configured(self):
        handler = self.handler()
        handler.config["server"].pop("ota_download_base_url")
        handler._bin_cache["files_by_model"] = {
            "bread-compact-wifi-lcd": [("1.1.0", "robot_1.1.0.bin")]
        }
        result = await self.response(handler)
        self.assertEqual("http://127.0.0.1:8004/xiaozhi/ota/download/robot_1.1.0.bin", result["firmware"]["url"])

    async def test_device_mcp_can_initialize_without_camera_configuration(self):
        from core.providers.tools.device_mcp.mcp_handler import send_mcp_initialize_message

        conn = NS(websocket=NS(send=AsyncMock()), features={"mcp": True})
        await send_mcp_initialize_message(conn)
        message = json.loads(conn.websocket.send.await_args.args[0])
        self.assertEqual("initialize", message["payload"]["method"])
        self.assertEqual({"roots", "sampling"}, set(message["payload"]["params"]["capabilities"]))

    async def test_websocket_audio_preserves_raw_opus_packets_and_order(self):
        conn = NS(websocket=NS(send=AsyncMock()), logger=Mock())
        flow = {"packet_count": 0}
        packets = [b"\xf8\xff\xfe", b"next-frame"]
        for packet in packets:
            await _do_send_audio(conn, packet, flow)
        self.assertEqual(packets, [call.args[0] for call in conn.websocket.send.await_args_list])
        self.assertEqual(2, flow["packet_count"])

    async def test_device_hello_resets_mode_for_web_on_boot(self):
        from core.conversation.workspace_mode import WorkspaceMode
        from core.handle.helloHandle import handleHelloMessage
        from core.transport.connection import ConnectionHandler
        from core.transport.http_server import SimpleHttpServer

        with TemporaryDirectory() as directory:
            devices = {}
            workspace = WorkspaceMode(devices, Path(directory) / "mode.json")
            server = NS(workspace_mode=workspace, device_handlers=devices)
            http = NS(ws_server=server)

            async def hello(boot_id):
                conn = ConnectionHandler.__new__(ConnectionHandler)
                conn.server = server
                conn.device_id = "pet"
                conn.headers = {"boot-id": boot_id}
                conn._device_hello_seen = conn._closing = False
                conn.features = {}
                conn.welcome_msg = {"type": "hello"}
                conn.websocket = NS(send=AsyncMock())
                await handleHelloMessage(conn, {})
                self.assertIs(devices["pet"], conn)
                return conn

            async def web_mode():
                response = await SimpleHttpServer.mode(http, NS(method="GET"))
                return json.loads(response.text)["data"]

            await workspace.select("study")
            ready = await workspace.study()
            rejected = await SimpleHttpServer.study(http, NS(
                method="POST", json=AsyncMock(return_value={"sessionId": ready["id"], "action": "start"}),
            ))
            self.assertEqual(rejected.status, 400)
            boot = "abcdef1234567890"
            await hello(boot)
            await workspace.select("study")
            await workspace.study("start")
            previous = await web_mode()
            same_boot_conn = await hello(boot)
            await handleHelloMessage(same_boot_conn, {})
            self.assertEqual((await web_mode())["revision"], previous["revision"])
            await hello("abcdef1234567891")
            restarted = await web_mode()
            self.assertEqual((restarted["mode"], restarted["revision"], restarted["studyResumeUntil"]),
                             ("standard", previous["revision"] + 1, None))
            await workspace.select("chat")
            await hello(None)
            self.assertEqual((await web_mode())["mode"], "standard")

    def test_current_device_messages_keep_mcp_listening_and_abort(self):
        registry = TextMessageHandlerRegistry()
        for name in ["hello", "mcp", "listen", "abort", "ping"]:
            self.assertIsNotNone(registry.get_handler(name))
        self.assertIsNone(registry.get_handler("iot"))
