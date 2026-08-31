"""Tests for the dependency-free parts of the GDS client."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import AsyncMock

if "aiohttp" not in sys.modules:
    aiohttp = ModuleType("aiohttp")
    aiohttp.ClientError = type("ClientError", (Exception,), {})
    aiohttp.ClientResponse = type("ClientResponse", (), {})
    aiohttp.ClientSession = type("ClientSession", (), {})
    sys.modules["aiohttp"] = aiohttp

_SPEC = importlib.util.spec_from_file_location(
    "grandstream_api",
    Path(__file__).parents[1] / "custom_components" / "grandstream_gds" / "api.py",
)
assert _SPEC and _SPEC.loader
_API = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _API
_SPEC.loader.exec_module(_API)


class ChallengeHashTests(unittest.TestCase):
    """Verify the documented challenge formulas."""

    def test_admin_challenge_hash(self) -> None:
        self.assertEqual(
            _API.challenge_hash("challenge", _API.ADMIN_SALT, "secret"),
            "b4a3c5049ca21345c0f18d6b2156f2f5",
        )

    def test_door_challenge_hash_uses_remote_pin(self) -> None:
        self.assertEqual(
            _API.challenge_hash("challenge", "1234", "secret"),
            "24b49f64dd5fb2cf14a069d8f2be9130",
        )

    def test_jpeg_challenge_differs_from_admin(self) -> None:
        self.assertNotEqual(
            _API.challenge_hash("challenge", _API.JPEG_SALT, "secret"),
            _API.challenge_hash("challenge", _API.ADMIN_SALT, "secret"),
        )

    def test_door_pins_produce_distinct_responses(self) -> None:
        self.assertNotEqual(
            _API.challenge_hash("challenge", "1111", "secret"),
            _API.challenge_hash("challenge", "2222", "secret"),
        )


class DirectCallTests(unittest.IsolatedAsyncioTestCase):
    """Verify the documented HTTP direct SIP call commands."""

    async def asyncSetUp(self) -> None:
        self.client = _API.GrandstreamGDSClient(
            None, "192.168.1.10", "admin", "secret"
        )
        self.client.login = AsyncMock()
        self.client._xml_request = AsyncMock()

    async def test_start_call(self) -> None:
        await self.client.start_call("192.168.1.50")
        self.client.login.assert_awaited_once()
        self.client._xml_request.assert_awaited_once_with(
            "/goform/config",
            {"cmd": "call", "call_type": 1, "call_num": "192.168.1.50"},
        )

    async def test_hangup_call(self) -> None:
        await self.client.hangup_call()
        self.client.login.assert_awaited_once()
        self.client._xml_request.assert_awaited_once_with(
            "/goform/config",
            {"cmd": "call", "call_type": 0, "call_num": ""},
        )

    async def test_door_settings_are_discovered(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P10457>1234</P10457>
            <P15450>1</P15450><P15460>5678</P15460>
            <P15424>1</P15424><P10462>1004,</P10462></Configuration>
        """
        settings = await self.client.get_door_settings()
        self.assertEqual(settings.remote_pin, "1234")
        self.assertTrue(settings.door_2_enabled)
        self.assertEqual(settings.remote_pin_2, "5678")
        self.assertEqual(settings.http_api_mode, 1)
        self.assertEqual(settings.doorbell_call_number, "1004")

    async def test_doorbell_number_is_only_configured_when_empty(self) -> None:
        self.client._xml_request.return_value = (
            "<Configuration><ResCode>0</ResCode><P10462></P10462></Configuration>"
        )
        number = await self.client.configure_doorbell_call_number_if_empty("1004")
        self.assertEqual(number, "1004")
        self.client._xml_request.assert_awaited_with(
            "/goform/config", {"cmd": "set", "P10462": "1004"}
        )

    async def test_existing_doorbell_number_is_not_overwritten(self) -> None:
        self.client._xml_request.return_value = (
            "<Configuration><ResCode>0</ResCode><P10462>1005</P10462></Configuration>"
        )
        number = await self.client.configure_doorbell_call_number_if_empty("1004")
        self.assertEqual(number, "1005")
        self.assertEqual(self.client._xml_request.await_count, 1)

    async def test_masked_pin_requires_manual_fallback(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P10457>********</P10457>
            <P15450>0</P15450><P15424>1</P15424></Configuration>
        """
        settings = await self.client.get_door_settings()
        self.assertIsNone(settings.remote_pin)
        self.assertFalse(settings.door_2_enabled)
        self.assertIsNone(settings.remote_pin_2)

    async def test_access_settings_are_discovered(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P12054>1</P12054>
            <P901>8443</P901><P903>8554</P903>
            <P15512>media-secret</P15512></Configuration>
        """
        settings = await self.client.get_access_settings()
        self.assertTrue(settings.use_ssl)
        self.assertEqual(settings.web_port, 8443)
        self.assertEqual(settings.rtsp_port, 8554)
        self.assertEqual(settings.rtsp_password, "media-secret")

    async def test_all_sip_accounts_are_discovered_without_passwords(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode>
            <P271>1</P271><P47>ha.example.net</P47><P35>1000</P35>
            <P401>1</P401><P402>192.168.1.20</P402><P404>2000</P404>
            <P501>0</P501><P502>pbx.example.net</P502><P504>3000</P504>
            <P601>1</P601><P602></P602><P604></P604>
            <P34>must-not-be-returned</P34></Configuration>
        """
        accounts = await self.client.get_sip_accounts()
        self.assertEqual(len(accounts), 4)
        self.assertEqual((accounts[0].server, accounts[0].user_id), ("ha.example.net", "1000"))
        self.assertTrue(accounts[1].active)
        self.assertFalse(accounts[2].active)
        self.assertIsNone(accounts[3].server)

    async def test_masked_rtsp_password_uses_web_password(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P12054>0</P12054>
            <P901>80</P901><P903>554</P903><P15512>********</P15512>
            </Configuration>
        """
        settings = await self.client.get_access_settings()
        self.assertFalse(settings.use_ssl)
        self.assertIsNone(settings.rtsp_password)

    async def test_live_system_status(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P89>GDS3710</P89>
            <P68>1.0.11.23</P68><P15009>3 days</P15009>
            <P499>1</P499><Systemp>42.5 C</Systemp><atp_in>0</atp_in>
            <doorctrl0>1</doorctrl0><doorctrl1>0</doorctrl1><do>1</do>
            <di0>0</di0><di1>1</di1></Configuration>
        """
        status = await self.client.get_system_status()
        self.assertEqual(status.model, "GDS3710")
        self.assertEqual(status.temperature, 42.5)
        self.assertTrue(status.sip_registered)
        self.assertTrue(status.door_1)
        self.assertFalse(status.door_2)
        self.assertFalse(status.tamper)
        self.assertTrue(status.alarm_output)
        self.assertFalse(status.alarm_input_1)
        self.assertTrue(status.alarm_input_2)

    async def test_missing_optional_status_is_supported(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode><P89>GDS3710</P89></Configuration>
        """
        status = await self.client.get_system_status()
        self.assertIsNone(status.temperature)
        self.assertIsNone(status.alarm_input_1)

    async def test_alternate_temperature_field_name(self) -> None:
        self.client._xml_request.return_value = """
            <Configuration><ResCode>0</ResCode>
            <system_temperature>39 C</system_temperature></Configuration>
        """
        status = await self.client.get_system_status()
        self.assertEqual(status.temperature, 39.0)
        self.assertEqual(self.client.last_system_info["system_temperature"], "39 C")

    async def test_configure_time(self) -> None:
        await self.client.configure_time(
            ntp_server="ntp.example.org",
            timezone_code=17,
            daylight_saving=True,
            update_interval=120,
        )
        self.client._xml_request.assert_awaited_once_with(
            "/goform/config",
            {
                "cmd": "set",
                "P5006": 1,
                "P30": "ntp.example.org",
                "P10006": 120,
                "P64": 17,
                "P10004": 1,
            },
        )

if __name__ == "__main__":
    unittest.main()
