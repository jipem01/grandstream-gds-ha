"""Config flow for Grandstream GDS37xx."""

from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.zeroconf import ZeroconfServiceInfo
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    CONF_USE_SSL,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GrandstreamAuthError, GrandstreamConnectionError, GrandstreamGDSClient
from .const import (
    CONF_ENABLE_DOOR_2,
    CONF_REMOTE_PIN,
    CONF_REMOTE_PIN_2,
    CONF_RTSP_PORT,
    CONF_STREAM,
    CONF_VERIFY_SSL,
    CONF_WEBHOOK_ID,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_RTSP_PORT,
    DEFAULT_STREAM,
    DOMAIN,
)


class GrandstreamGDSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the UI setup flow."""

    VERSION = 1
    _discovery: dict[str, Any] | None = None

    def _schema(self, defaults: dict[str, Any] | None = None) -> vol.Schema:
        """Build the setup schema with optional discovery defaults."""
        defaults = defaults or {}
        host = (
            vol.Required(CONF_HOST, default=defaults[CONF_HOST])
            if CONF_HOST in defaults
            else vol.Required(CONF_HOST)
        )
        schema: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str,
            host: str,
            vol.Required(CONF_USERNAME, default="admin"): str,
            vol.Required(CONF_PASSWORD): str,
            vol.Required(CONF_REMOTE_PIN): str,
            vol.Required(CONF_ENABLE_DOOR_2, default=False): bool,
            vol.Optional(CONF_REMOTE_PIN_2): str,
            vol.Required(CONF_USE_SSL, default=defaults.get(CONF_USE_SSL, True)): bool,
            vol.Required(CONF_VERIFY_SSL, default=False): bool,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): int,
            vol.Required(CONF_RTSP_PORT, default=DEFAULT_RTSP_PORT): int,
            vol.Required(CONF_STREAM, default=DEFAULT_STREAM): vol.In([0, 4, 8]),
        }
        return vol.Schema(schema)

    async def _validate_and_create(self, user_input: dict[str, Any]):
        """Validate credentials and create a config entry."""
        client = GrandstreamGDSClient(
            async_get_clientsession(
                self.hass, verify_ssl=user_input[CONF_VERIFY_SSL]
            ),
            user_input[CONF_HOST],
            user_input[CONF_USERNAME],
            user_input[CONF_PASSWORD],
            port=user_input[CONF_PORT],
            use_ssl=user_input[CONF_USE_SSL],
            verify_ssl=user_input[CONF_VERIFY_SSL],
        )
        await client.login()
        unique_id = self.unique_id or user_input[CONF_HOST].lower()
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
        data = dict(user_input)
        if not data[CONF_ENABLE_DOOR_2]:
            data.pop(CONF_REMOTE_PIN_2, None)
        data[CONF_WEBHOOK_ID] = secrets.token_hex(32)
        return self.async_create_entry(title=user_input[CONF_NAME], data=data)

    async def async_step_user(self, user_input=None):
        """Collect and validate device details."""
        errors = {}
        if user_input is not None:
            try:
                if user_input[CONF_ENABLE_DOOR_2] and not user_input.get(
                    CONF_REMOTE_PIN_2
                ):
                    errors[CONF_REMOTE_PIN_2] = "required_door_2_pin"
                else:
                    return await self._validate_and_create(user_input)
            except GrandstreamAuthError:
                errors["base"] = "invalid_auth"
            except GrandstreamConnectionError:
                errors["base"] = "cannot_connect"
        schema = self._schema()
        schema = self.add_suggested_values_to_schema(
            schema,
            {CONF_REMOTE_PIN_2: user_input.get(CONF_REMOTE_PIN_2, "")}
            if user_input
            else {},
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo):
        """Handle a GDS announced through Bonjour/mDNS."""
        service_name = discovery_info.name.rstrip(".")
        if not service_name.lower().startswith("gds"):
            return self.async_abort(reason="not_grandstream_gds")

        properties = discovery_info.properties or {}
        discovered_id = (
            properties.get("mac")
            or properties.get("serial")
            or discovery_info.hostname.rstrip(".")
        )
        await self.async_set_unique_id(str(discovered_id).lower().replace(":", ""))
        self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.host})
        self.context["title_placeholders"] = {"name": service_name}
        self._discovery = {
            CONF_NAME: service_name,
            CONF_HOST: discovery_info.host,
            CONF_PORT: discovery_info.port,
            CONF_USE_SSL: discovery_info.type.startswith("_https"),
        }
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(self, user_input=None):
        """Confirm and authenticate a discovered GDS."""
        if self._discovery is None:
            return self.async_abort(reason="discovery_error")
        errors = {}
        if user_input is not None:
            merged = {**self._discovery, **user_input}
            try:
                if merged[CONF_ENABLE_DOOR_2] and not merged.get(CONF_REMOTE_PIN_2):
                    errors[CONF_REMOTE_PIN_2] = "required_door_2_pin"
                else:
                    return await self._validate_and_create(merged)
            except GrandstreamAuthError:
                errors["base"] = "invalid_auth"
            except GrandstreamConnectionError:
                errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default="admin"): str,
                vol.Required(CONF_PASSWORD): str,
                vol.Required(CONF_REMOTE_PIN): str,
                vol.Required(CONF_ENABLE_DOOR_2, default=False): bool,
                vol.Optional(CONF_REMOTE_PIN_2): str,
                vol.Required(CONF_VERIFY_SSL, default=False): bool,
                vol.Required(CONF_RTSP_PORT, default=DEFAULT_RTSP_PORT): int,
                vol.Required(CONF_STREAM, default=DEFAULT_STREAM): vol.In([0, 4, 8]),
            }
        )
        return self.async_show_form(
            step_id="zeroconf_confirm", data_schema=schema, errors=errors
        )
