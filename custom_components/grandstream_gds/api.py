"""Asynchronous client for the Grandstream GDS37xx HTTP API."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import md5
import re
from typing import Any
from xml.etree import ElementTree

from aiohttp import ClientError, ClientResponse, ClientSession

ADMIN_SALT = "GDS3710lZpRsFzCbM"
JPEG_SALT = "GDS3710lDyTlHwNgZ"


@dataclass(frozen=True, slots=True)
class DoorSettings:
    """Door configuration read from the GDS."""

    remote_pin: str | None
    door_2_enabled: bool
    remote_pin_2: str | None
    http_api_mode: int
    doorbell_call_number: str | None


@dataclass(frozen=True, slots=True)
class AccessSettings:
    """Network and media access configuration read from the GDS."""

    use_ssl: bool
    web_port: int
    rtsp_port: int
    rtsp_password: str | None


@dataclass(frozen=True, slots=True)
class SipAccountSettings:
    """Non-secret SIP account values used for account selection."""

    index: int
    active: bool
    server: str | None
    user_id: str | None


@dataclass(frozen=True, slots=True)
class SystemStatus:
    """Live status values returned by the GDS sysinfo endpoint."""

    model: str | None
    firmware: str | None
    uptime: str | None
    temperature: float | None
    sip_registered: bool | None
    tamper: bool | None
    door_1: bool | None
    door_2: bool | None
    alarm_output: bool | None
    alarm_input_1: bool | None
    alarm_input_2: bool | None


class GrandstreamError(Exception):
    """Base API error."""


class GrandstreamAuthError(GrandstreamError):
    """Authentication failed."""


class GrandstreamConnectionError(GrandstreamError):
    """The device could not be reached."""


def challenge_hash(challenge: str, secret: str, password: str) -> str:
    """Return the lowercase Grandstream challenge response."""
    return md5(f"{challenge}:{secret}:{password}".encode()).hexdigest()  # noqa: S324


def _xml_value(payload: str, name: str) -> str | None:
    try:
        node = ElementTree.fromstring(payload).find(name)
    except ElementTree.ParseError as err:
        raise GrandstreamError("Invalid XML returned by the GDS") from err
    return node.text if node is not None else None


def _dial_number(value: str | None) -> str | None:
    """Normalize a single GDS dial value, including its common trailing comma."""
    normalized = (value or "").strip().rstrip(",").strip()
    return normalized or None


class GrandstreamGDSClient:
    """Client using a Home Assistant-managed aiohttp session."""

    def __init__(
        self,
        session: ClientSession,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 443,
        use_ssl: bool = True,
        verify_ssl: bool = False,
    ) -> None:
        self._session = session
        self.host = host
        self.username = username
        self._password = password
        self._ssl = verify_ssl if use_ssl else None
        scheme = "https" if use_ssl else "http"
        default_port = 443 if use_ssl else 80
        suffix = "" if port == default_port else f":{port}"
        self.base_url = f"{scheme}://{host}{suffix}"
        self._cookies: dict[str, str] = {}
        self.last_system_info: dict[str, str | None] = {}

    async def _request(self, path: str, params: dict[str, Any]) -> ClientResponse:
        try:
            response = await self._session.get(
                f"{self.base_url}{path}",
                params=params,
                cookies=self._cookies,
                ssl=self._ssl,
            )
            response.raise_for_status()
            return response
        except ClientError as err:
            raise GrandstreamConnectionError(str(err)) from err

    async def _xml_request(self, path: str, params: dict[str, Any]) -> str:
        response = await self._request(path, params)
        payload = await response.text()
        result = _xml_value(payload, "ResCode")
        if result not in (None, "0"):
            message = _xml_value(payload, "RetMsg") or "GDS request failed"
            raise GrandstreamError(message)
        return payload

    async def login(self) -> None:
        """Authenticate the shared cookie jar against the administration API."""
        first = await self._xml_request(
            "/goform/login", {"cmd": "login", "user": self.username, "type": 0}
        )
        challenge = _xml_value(first, "ChallengeCode")
        if not challenge:
            raise GrandstreamAuthError("The GDS did not return a challenge")
        authcode = challenge_hash(challenge, ADMIN_SALT, self._password)
        try:
            response = await self._request(
                "/goform/login",
                {
                    "cmd": "login",
                    "user": self.username,
                    "authcode": authcode,
                    "type": 0,
                },
            )
            second = await response.text()
        except GrandstreamError as err:
            raise GrandstreamAuthError(str(err)) from err
        if _xml_value(second, "ResCode") != "0":
            raise GrandstreamAuthError("Invalid GDS credentials")
        self._cookies.update({name: morsel.value for name, morsel in response.cookies.items()})

    async def get_door_settings(self) -> DoorSettings:
        """Read remote PINs and Door 2 capability from the authenticated GDS."""
        await self.login()
        payload = await self._xml_request(
            "/goform/config", {"cmd": "get", "type": "door"}
        )

        def readable_pin(name: str) -> str | None:
            value = _xml_value(payload, name)
            if not value or not value.isdigit() or len(value) > 8:
                return None
            return value

        door_2_enabled = _xml_value(payload, "P15450") == "1"
        mode = _xml_value(payload, "P15424")
        return DoorSettings(
            remote_pin=readable_pin("P10457"),
            door_2_enabled=door_2_enabled,
            remote_pin_2=readable_pin("P15460") if door_2_enabled else None,
            http_api_mode=int(mode) if mode and mode.isdigit() else 0,
            doorbell_call_number=_dial_number(_xml_value(payload, "P10462")),
        )

    async def configure_doorbell_call_number_if_empty(
        self, default_number: str
    ) -> str:
        """Set the doorbell destination only when the GDS has no configured value."""
        number = _dial_number(default_number)
        if not number:
            raise ValueError("The default doorbell call number cannot be empty")
        settings = await self.get_door_settings()
        if settings.doorbell_call_number:
            return settings.doorbell_call_number
        await self.login()
        await self._xml_request(
            "/goform/config", {"cmd": "set", "P10462": number}
        )
        return number

    async def get_access_settings(self) -> AccessSettings:
        """Read HTTP(S), RTSP port, and optional dedicated RTSP password."""
        await self.login()
        payload = await self._xml_request(
            "/goform/config", {"cmd": "get", "type": "access"}
        )

        def port_value(name: str, default: int) -> int:
            value = _xml_value(payload, name)
            if value and value.isdigit() and 1 <= int(value) <= 65535:
                return int(value)
            return default

        use_ssl = _xml_value(payload, "P12054") == "1"
        password = _xml_value(payload, "P15512")
        if password and set(password) <= {"*"}:
            password = None
        return AccessSettings(
            use_ssl=use_ssl,
            web_port=port_value("P901", 443 if use_ssl else 80),
            rtsp_port=port_value("P903", 554),
            rtsp_password=password or None,
        )

    async def get_sip_accounts(self) -> list[SipAccountSettings]:
        """Read the four SIP accounts without exposing authentication secrets."""
        await self.login()
        payload = await self._xml_request(
            "/goform/config", {"cmd": "get", "type": "sip"}
        )
        # These P-values are published in the GDS37xx HTTP API. Account 1 uses
        # the older phone-family identifiers; accounts 2-4 use a regular offset.
        fields = (
            ("P271", "P47", "P35"),
            ("P401", "P402", "P404"),
            ("P501", "P502", "P504"),
            ("P601", "P602", "P604"),
        )
        return [
            SipAccountSettings(
                index=index,
                active=_xml_value(payload, active) == "1",
                server=(_xml_value(payload, server) or "").strip() or None,
                user_id=(_xml_value(payload, user) or "").strip() or None,
            )
            for index, (active, server, user) in enumerate(fields, start=1)
        ]

    async def get_system_status(self) -> SystemStatus:
        """Read live sensors and diagnostic status in a single request."""
        await self.login()
        payload = await self._xml_request(
            "/goform/config", {"cmd": "get", "type": "sysinfo"}
        )
        try:
            root = ElementTree.fromstring(payload)
        except ElementTree.ParseError as err:
            raise GrandstreamError("Invalid XML returned by the GDS") from err
        self.last_system_info = {node.tag: node.text for node in root}

        def boolean(name: str) -> bool | None:
            value = _xml_value(payload, name)
            return value == "1" if value in ("0", "1") else None

        raw_temperature = next(
            (
                value
                for name, value in self.last_system_info.items()
                if name.casefold().replace("_", "")
                in ("systemp", "systemtemp", "systemtemperature", "temperature", "temp")
                and value
            ),
            None,
        )
        match = re.search(r"-?\d+(?:\.\d+)?", raw_temperature or "")
        return SystemStatus(
            model=_xml_value(payload, "P89"),
            firmware=_xml_value(payload, "P68") or _xml_value(payload, "P70"),
            uptime=_xml_value(payload, "P15009"),
            temperature=float(match.group()) if match else None,
            sip_registered=boolean("P499"),
            tamper=boolean("atp_in"),
            door_1=boolean("doorctrl0"),
            door_2=boolean("doorctrl1"),
            alarm_output=boolean("do"),
            alarm_input_1=boolean("di0"),
            alarm_input_2=boolean("di1"),
        )

    async def configure_time(
        self,
        *,
        ntp_server: str,
        timezone_code: int,
        daylight_saving: bool,
        update_interval: int = 1440,
        daylight_saving_rule: str | None = None,
    ) -> None:
        """Configure NTP, time zone and daylight saving settings."""
        await self.login()
        params: dict[str, Any] = {
            "cmd": "set",
            "P5006": 1,
            "P30": ntp_server,
            "P10006": update_interval,
            "P64": timezone_code,
            "P10004": int(daylight_saving),
        }
        if daylight_saving_rule is not None:
            params["P10005"] = daylight_saving_rule
        await self._xml_request("/goform/config", params)

    async def open_door(self, remote_pin: str) -> None:
        """Open door 1 using the dedicated challenge/response API."""
        first = await self._xml_request(
            "/goform/apicmd", {"cmd": 0, "user": self.username}
        )
        challenge = _xml_value(first, "ChallengeCode")
        id_code = _xml_value(first, "IDCode")
        if not challenge or not id_code:
            raise GrandstreamAuthError("The GDS did not return door credentials")
        await self._xml_request(
            "/goform/apicmd",
            {
                "cmd": 1,
                "user": self.username,
                "authcode": challenge_hash(challenge, remote_pin, self._password),
                "idcode": id_code,
                "type": 1,
            },
        )

    async def configure_event_notifications(self, webhook_url: str) -> None:
        """Configure POST event notifications to a Home Assistant webhook."""
        await self.login()
        await self._xml_request(
            "/goform/config",
            {
                "cmd": "set",
                "P15410": 1,
                "P15417": 2 if webhook_url.startswith("https://") else 1,
                "P15553": 0,
                "P15413": webhook_url,
            },
        )

    async def start_call(self, destination: str) -> None:
        """Ask the GDS to start a direct SIP call to a number or IP address."""
        await self.login()
        await self._xml_request(
            "/goform/config",
            {"cmd": "call", "call_type": 1, "call_num": destination},
        )

    async def hangup_call(self) -> None:
        """Ask the GDS to end its current SIP call."""
        await self.login()
        await self._xml_request(
            "/goform/config",
            {"cmd": "call", "call_type": 0, "call_num": ""},
        )

    async def snapshot(self) -> bytes:
        """Fetch a JPEG snapshot using the dedicated media login."""
        first = await self._xml_request(
            "/goform/login", {"cmd": "login", "user": self.username, "type": 1}
        )
        challenge = _xml_value(first, "ChallengeCode")
        if not challenge:
            raise GrandstreamAuthError("The GDS did not return a JPEG challenge")
        response = await self._request(
            "/goform/login",
            {
                "cmd": "login",
                "user": self.username,
                "authcode": challenge_hash(challenge, JPEG_SALT, self._password),
                "type": 1,
            },
        )
        payload = await response.text()
        if _xml_value(payload, "ResCode") != "0":
            raise GrandstreamAuthError(_xml_value(payload, "RetMsg") or "JPEG login failed")
        self._cookies.update({name: morsel.value for name, morsel in response.cookies.items()})
        response = await self._request("/snapshot/view0.jpg", {})
        return await response.read()
