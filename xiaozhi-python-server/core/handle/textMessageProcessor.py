import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.transport.connection import ConnectionHandler
from core.handle.textMessageHandlerRegistry import TextMessageHandlerRegistry

TAG = __name__


class TextMessageProcessor:
    """消息处理器主类"""

    def __init__(self, registry: TextMessageHandlerRegistry):
        self.registry = registry

    async def process_message(self, conn: "ConnectionHandler", message: str) -> None:
        """处理消息的主入口"""
        try:
            # 解析JSON消息
            msg_json = json.loads(message)

            # 处理JSON消息
            if isinstance(msg_json, dict):
                message_type = msg_json.get("type")

                # 记录日志
                # MCP replies include frequent control-panel snapshots. Keep
                # their full payload out of normal logs; failures are logged
                # by the MCP handler below.
                if message_type not in ("mcp", "bluetooth_movement"):
                    conn.logger.bind(tag=TAG).info(f"收到{message_type}消息：{message}")

                if message_type == "bluetooth_movement":
                    active = msg_json.get("active")
                    if type(active) is bool and (getattr(conn, "features", None) or {}).get("bluetooth_movement_live") is True:
                        from core.conversation.growth import accept_bluetooth_movement
                        await accept_bluetooth_movement(conn, msg_json.get("bluetoothMovement"), active=active)
                    return

                if message_type == "ota_progress":
                    server = getattr(conn, "server", None)
                    handler = getattr(server, "esp32_ota_handler", None)
                    if handler:
                        handler.accept_progress(conn, msg_json)
                    return

                if message_type == "wake_word_config_result":
                    from core.device.wake_word import accept_ack
                    accept_ack(conn, msg_json)
                    return

                if message_type in ('bluetooth_control', 'bluetooth_control_cancel'):
                    from core.device.bluetooth_notice import handle_event
                    await handle_event(conn, msg_json)
                    return

                # 获取并执行处理器
                handler = self.registry.get_handler(message_type)
                if handler:
                    await handler.handle(conn, msg_json)
                else:
                    conn.logger.bind(tag=TAG).error(f"收到未知类型消息：{message}")
            # 处理纯数字消息
            elif isinstance(msg_json, int):
                conn.logger.bind(tag=TAG).info(f"收到数字消息：{message}")
                await conn.websocket.send(message)

        except json.JSONDecodeError:
            # 非JSON消息直接转发
            conn.logger.bind(tag=TAG).error(f"解析到错误的消息：{message}")
            await conn.websocket.send(message)
