"""Asynchronous client for the Grandstream GDS37xx HTTP API."""

from __future__ import annotations

from hashlib import md5
from typing import Any
from xml.etree import ElementTree

from aiohttp import ClientError, ClientResponse, ClientSession

ADMIN_SALT = "GDS3710lZpRsFzCbM"
JPEG_SALT = "GDS3710lDyTlHwNgZ"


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
