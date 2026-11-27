"""Shared MCP calls for HTTP handlers that operate on a connected device."""
import json


class DeviceMcpHandler:
    def __init__(self, ws_server=None):
        self.ws_server = ws_server

    async def _call(self, handler, name, arguments):
        from core.providers.tools.device_mcp.mcp_handler import call_mcp_tool
        client = getattr(handler, "mcp_client", None)
        if client is None:
            raise RuntimeError("设备控制尚未就绪")
        mapped = next((key for key, value in client.name_mapping.items() if value == name), name)
        return await call_mcp_tool(handler, client, mapped, json.dumps(arguments), timeout=5)
