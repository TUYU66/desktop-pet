import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from core.api.device_panel_handler import DevicePanelHandler


class VolumeTests(unittest.IsolatedAsyncioTestCase):
    def panel(self, connected=True):
        conn = SimpleNamespace(stop_event=Mock(is_set=Mock(return_value=False)))
        api = DevicePanelHandler(SimpleNamespace(device_handlers={"device": conn} if connected else {}))
        api.authorized = Mock(return_value=True)
        api.supported = Mock(return_value={"self.audio_speaker.set_volume"})
        api._call = AsyncMock()
        return api

    async def set_volume(self, api, value):
        return await api.handle(SimpleNamespace(method="POST", json=AsyncMock(return_value={
            "deviceId": "device", "action": "volume", "value": value,
        })))

    async def test_reads_sets_and_verifies_device_volume(self):
        api = self.panel()
        api._call.side_effect = ['true', '{"audio_speaker":{"volume":20}}']
        response = await self.set_volume(api, 20)
        data = json.loads(response.text)["data"]
        self.assertEqual(data["confirmation"], "verified")
        self.assertEqual(data["selected"]["hardware"]["audio_speaker"]["volume"], 20)
        self.assertEqual([call.args[1] for call in api._call.call_args_list],
                         ["self.audio_speaker.set_volume", "self.get_device_status"])

    async def test_unconfirmed_write_is_not_success(self):
        api = self.panel()
        api._call.side_effect = ['true', '{"audio_speaker":{"volume":60}}']
        response = await self.set_volume(api, 20)
        self.assertEqual(response.status, 400)

    async def test_offline_does_not_send_command(self):
        api = self.panel(connected=False)
        response = await self.set_volume(api, 20)
        self.assertEqual(response.status, 400)
        api._call.assert_not_called()

    async def test_rejects_invalid_volume(self):
        api = self.panel()
        for value in (-1, 101, True, "20", 20.5):
            response = await self.set_volume(api, value)
            self.assertEqual(response.status, 400)
        api._call.assert_not_called()
