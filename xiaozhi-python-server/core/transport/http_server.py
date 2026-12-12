import asyncio
from aiohttp import web
from config.logger import setup_logging
from core.api.ota_handler import OTAHandler
from core.api.device_command_handler import DeviceCommandHandler
from core.api.chat_handler import ChatHandler
from core.api.device_panel_handler import DevicePanelHandler
from core.api.calibration_handler import CalibrationHandler
from core.api.tuning_handler import TuningHandler
from core.api.stm32_ota_handler import Stm32OtaHandler
from core.api.esp32_ota_handler import Esp32OtaHandler
from core.api.music_handler import MusicHandler
from core.api.netease_handler import NeteaseHandler
from core.device.wake_word import WakeWordSync
from core.api.reminder_handler import ReminderHandler
from core.api.internal_auth import internal_auth

TAG = __name__


class SimpleHttpServer:
    async def mode(self, request):
        from core.conversation.workspace_mode import StudyExitRequired
        workspace = self.ws_server.workspace_mode
        if request.method == "GET":
            return web.json_response({"code": 0, "data": workspace.snapshot()})
        try:
            body = await request.json()
            await workspace.select(body.get("mode") if isinstance(body, dict) else None, announce=True, confirmation=body.get("confirmation") if isinstance(body, dict) else None)
            return web.json_response({"code": 0, "data": workspace.snapshot()})
        except StudyExitRequired as required:
            return web.json_response({"code": 0, "data": {"confirmation": required.confirmation, "prompt": str(required)}})
        except ValueError as error:
            return web.json_response({"code": 400, "msg": str(error)}, status=400)

    async def study(self, request):
        from core.conversation.study import TIMER_ACTIONS
        workspace = self.ws_server.workspace_mode
        try:
            if request.method == "GET":
                session = await workspace.study()
            else:
                body = await request.json()
                if not isinstance(body, dict) or not isinstance(body.get("sessionId"), str) or body.get("action") not in (*TIMER_ACTIONS, "break_interval", "light_playlist", "playback_mode"):
                    raise ValueError("专注操作无效")
                session = await workspace.study(body["action"], body["sessionId"], body.get("breakMinutes"), body.get("playlistId"), body.get("reminderText"), body.get("playbackMode"))
            return web.json_response({"code": 0, "data": session})
        except ValueError as error:
            return web.json_response({"code": 400, "msg": str(error)}, status=400)

    async def chat_topic(self, request):
        workspace = self.ws_server.workspace_mode
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("闲聊话题参数无效")
            if body.keys() == {"autoChatTopic"}:
                await workspace.set_auto_chat_topic(body["autoChatTopic"])
            elif body.keys() == {"title", "revision"} and type(body["revision"]) is int:
                await workspace.choose_topic(body["title"], revision=body["revision"])
            elif body.keys() == {"endChat", "revision"} and body["endChat"] is True and type(body["revision"]) is int:
                await workspace.end_chat(body["revision"])
            else:
                raise ValueError("闲聊话题参数无效")
            return web.json_response({"code": 0, "data": workspace.snapshot()})
        except ValueError as error:
            return web.json_response({"code": 400, "msg": str(error)}, status=400)

    async def growth(self, request):
        from core.conversation.growth import snapshot, sync_reminder_awards
        await sync_reminder_awards()
        return web.json_response({"code": 0, "data": await asyncio.to_thread(snapshot)})

    async def bluetooth_growth(self, request):
        from core.conversation.growth import bluetooth_movement_progress, bluetooth_movement_waiting
        progress = await asyncio.to_thread(bluetooth_movement_progress)
        connections = [conn for conn in getattr(self.ws_server, "device_handlers", {}).values()
                       if not conn.stop_event.is_set()]
        progress["waiting"] = not connections or any(bluetooth_movement_waiting(conn) for conn in connections)
        return web.json_response({"code": 0, "data": progress})

    async def companion_activity(self, request):
        from core.conversation.growth import companion_activity

        return web.json_response({"code": 0, "data": await asyncio.to_thread(companion_activity)})

    def __init__(self, config: dict, ws_server=None):
        self.config = config
        self.ws_server = ws_server
        self.logger = setup_logging()
        self.ota_handler = OTAHandler(config)
        self.device_command_handler = DeviceCommandHandler(config, ws_server)
        self.chat_handler = ChatHandler(config, ws_server)
        self.device_panel_handler = DevicePanelHandler(ws_server)
        self.calibration_handler = CalibrationHandler(ws_server)
        self.tuning_handler = TuningHandler(ws_server)
        self.stm32_ota_handler = Stm32OtaHandler(ws_server)
        self.esp32_ota_handler = Esp32OtaHandler(ws_server)
        if ws_server is not None:
            ws_server.esp32_ota_handler = self.esp32_ota_handler
        self.music_handler = MusicHandler(config, ws_server)
        self.netease_handler = NeteaseHandler(config, ws_server, self.music_handler)
        self.wake_word_sync = WakeWordSync(config, ws_server)
        self.reminder_handler = ReminderHandler(ws_server)

    def _get_websocket_url(self, local_ip: str, port: int) -> str:
        """获取websocket地址

        Args:
            local_ip: 本地IP地址
            port: 端口号

        Returns:
            str: websocket地址
        """
        server_config = self.config["server"]
        websocket_config = server_config.get("websocket")

        if websocket_config and "你" not in websocket_config:
            return websocket_config
        else:
            return f"ws://{local_ip}:{port}/xiaozhi/v1/"

    async def start(self):
        try:
            server_config = self.config["server"]
            host = server_config.get("http_ip", "127.0.0.1")
            port = int(server_config.get("http_port", 8003))

            if port:
                app = web.Application(middlewares=[internal_auth])
                app.add_routes(
                    [
                        # OTA 接口
                        web.get("/xiaozhi/ota/", self.ota_handler.handle_get),
                        web.post("/xiaozhi/ota/", self.ota_handler.handle_post),
                        web.options("/xiaozhi/ota/", self.ota_handler.handle_options),
                        web.get("/xiaozhi/ota/download/{filename}", self.ota_handler.handle_download),
                        web.options("/xiaozhi/ota/download/{filename}", self.ota_handler.handle_options),
                        # 视觉分析
                        # 设备控制 API
                        web.get("/xiaozhi/device/wake-word/status", self.wake_word_sync.status),
                        web.post("/xiaozhi/device/calibration", self.calibration_handler.handle),
                        web.get("/xiaozhi/device/tuning", self.tuning_handler.handle),
                        web.post("/xiaozhi/device/tuning", self.tuning_handler.handle),
                        web.get("/xiaozhi/device/panel", self.device_panel_handler.handle),
                        web.get("/xiaozhi/device/growth", self.growth),
                        web.get("/xiaozhi/device/growth/bluetooth", self.bluetooth_growth),
                        web.get("/xiaozhi/device/companion-experience", self.companion_activity),
                        web.get("/xiaozhi/device/mode", self.mode),
                        web.put("/xiaozhi/device/chat-topic", self.chat_topic),
                        web.get("/xiaozhi/device/study", self.study),
                        web.post("/xiaozhi/device/study", self.study),
                        web.put("/xiaozhi/device/mode", self.mode),
                        web.get("/xiaozhi/device/esp32-ota", self.esp32_ota_handler.handle),
                        web.post("/xiaozhi/device/esp32-ota", self.esp32_ota_handler.handle),
                        web.get("/xiaozhi/device/stm32-ota", self.stm32_ota_handler.handle),
                        web.post("/xiaozhi/device/stm32-ota", self.stm32_ota_handler.handle),
                        web.post("/xiaozhi/device/panel", self.device_panel_handler.handle),
                        web.post("/xiaozhi/device/command", self.device_command_handler.handle_command),
                        web.post("/xiaozhi/config/reload", self.device_command_handler.handle_reload),
                        web.get("/xiaozhi/device/list", self.device_command_handler.handle_list_devices),
                        web.get("/xiaozhi/music", self.music_handler.handle),
                        web.get("/xiaozhi/music/status", self.music_handler.handle_status),
                        web.get("/xiaozhi/music/details/{track_id}", self.music_handler.handle),
                        web.put("/xiaozhi/music", self.music_handler.handle),
                        web.post("/xiaozhi/music/control", self.music_handler.handle),
                        web.get("/xiaozhi/music/netease/{operation}", self.netease_handler.handle),
                        web.post("/xiaozhi/music/netease/{operation}", self.netease_handler.handle),
                        web.delete("/xiaozhi/music/netease/{operation}", self.netease_handler.handle),
                        web.delete("/xiaozhi/music/{track_id}", self.music_handler.handle),
                        # 文字输入 + 记忆管理
                        web.post("/xiaozhi/chat/send", self.chat_handler.handle_send),
                        web.get("/xiaozhi/chat/requests/{requestId}", self.chat_handler.handle_request_status),
                        web.post("/xiaozhi/reminders/announce", self.reminder_handler.handle_announce),
                        web.post("/xiaozhi/reminders/resolved", self.reminder_handler.handle_resolved),
                        web.delete("/xiaozhi/memory/{sessionId}", self.chat_handler.handle_clear_memory),
                    ]
                )

                # 运行服务
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, host, port)
                await site.start()

                # Keep the reconciliation loop alive with the HTTP service.
                await self.wake_word_sync.run()
        except Exception as e:
            self.logger.bind(tag=TAG).error(f"HTTP服务器启动失败: {e}")
            import traceback

            self.logger.bind(tag=TAG).error(f"错误堆栈: {traceback.format_exc()}")
            raise
