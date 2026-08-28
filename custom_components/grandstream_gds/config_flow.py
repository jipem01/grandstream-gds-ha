"""Config flow for Grandstream GDS37xx."""

from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import (
    GrandstreamAuthError,
    GrandstreamConnectionError,
    GrandstreamError,
    GrandstreamGDSClient,
)
from .const import (
    CONF_DOORBELL_CALL_NUMBER,
    CONF_ENABLE_DOOR_2,
    CONF_DIRECT_SIP_ENABLED,
    CONF_REMOTE_PIN,
    CONF_REMOTE_PIN_2,
    CONF_RTSP_PASSWORD,
    CONF_RTSP_PORT,
    CONF_SNAPSHOT_ALARM,
    CONF_SNAPSHOT_CALL,
    CONF_SNAPSHOT_DOORBELL,
    CONF_SNAPSHOT_DOOR_OPENING,
    CONF_SNAPSHOT_MOTION,
    CONF_SIP_BIND_ADDRESS,
    CONF_SIP_AUTH_ENABLED,
    CONF_SIP_AUTH_PASSWORD,
    CONF_SIP_AUTH_USERNAME,
    CONF_SIP_BROADCAST_NUMBER,
    CONF_SIP_PORT,
    CONF_SNMP_COMMUNITY,
    CONF_SNMP_ENABLED,
    CONF_SNMP_PORT,
    CONF_INCOMING_POPUP_ENABLED,
    CONF_INCOMING_POPUP_CALLED_NUMBERS,
    CONF_POPUP_CAMERA_STREAM,
    CONF_POPUP_RINGTONE_ENABLED,
    CONF_POPUP_RINGTONE_SOUND,
    CONF_POPUP_RINGTONE_VOLUME,
    CONF_POPUP_RINGTONE_REPEAT,
    CONF_POPUP_DOOR_1_LABEL,
    CONF_POPUP_DOOR_2_LABEL,
    CONF_POPUP_DOOR_1_ICON,
    CONF_POPUP_DOOR_2_ICON,
    CONF_POPUP_SHOW_BUTTON_TEXT,
    CONF_POPUP_HIDE_WHEN_CARD_VISIBLE,
    CONF_POPUP_ANSWER_ICON,
    CONF_POPUP_HANGUP_ICON,
    CONF_POPUP_MICROPHONE_ICON,
    CONF_POPUP_MUTE_ICON,
    CONF_POPUP_ANSWER_SHOW_TEXT,
    CONF_POPUP_HANGUP_SHOW_TEXT,
    CONF_POPUP_MICROPHONE_SHOW_TEXT,
    CONF_POPUP_MUTE_SHOW_TEXT,
    CONF_POPUP_DOOR_1_SHOW_TEXT,
    CONF_POPUP_DOOR_2_SHOW_TEXT,
    CONF_POPUP_CAMERA_ENTITY,
    CONF_POPUP_DOOR_1_ENTITY,
    CONF_POPUP_DOOR_2_ENTITY,
    CONF_POPUP_RINGING_ENTITY,
    CONF_POPUP_CALLING_ENTITY,
    CONF_POPUP_SIP_ACCOUNT,
    CONF_USE_SSL,
    CONF_VERIFY_SSL,
    CONF_WEBHOOK_ID,
    DEFAULT_NAME,
    DOMAIN,
)


class GrandstreamGDSConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the UI setup flow."""

    VERSION = 1
    _discovery: dict[str, Any] | None = None
    _pending_data: dict[str, Any] | None = None
    _pending_connection_data: dict[str, Any] | None = None
    _missing_pins: tuple[str, ...] = ()

    @staticmethod
    def async_get_options_flow(config_entry):
        """Return the options flow handler."""
        return GrandstreamGDSOptionsFlow()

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
        }
        return vol.Schema(schema)

    async def _validate_and_create(self, user_input: dict[str, Any]):
        """Detect the endpoint, validate credentials, and read device settings."""
        candidates: list[tuple[bool, bool, int]] = []
        if CONF_USE_SSL in user_input:
            use_ssl = user_input[CONF_USE_SSL]
            port = user_input[CONF_PORT]
            candidates.extend(
                [(True, True, port), (True, False, port)]
                if use_ssl
                else [(False, False, port)]
            )
        candidates.extend([(True, True, 443), (True, False, 443), (False, False, 80)])

        client = None
        door_settings = None
        access_settings = None
        selected_verify_ssl = False
        attempted: set[tuple[bool, bool, int]] = set()
        for use_ssl, verify_ssl, port in candidates:
            candidate = (use_ssl, verify_ssl, port)
            if candidate in attempted:
                continue
            attempted.add(candidate)
            candidate_client = GrandstreamGDSClient(
                async_get_clientsession(self.hass, verify_ssl=verify_ssl),
                user_input[CONF_HOST],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                port=port,
                use_ssl=use_ssl,
                verify_ssl=verify_ssl,
            )
            try:
                candidate_doors = await candidate_client.get_door_settings()
                candidate_access = await candidate_client.get_access_settings()
            except GrandstreamAuthError:
                raise
            except (GrandstreamConnectionError, GrandstreamError):
                continue
            client = candidate_client
            door_settings = candidate_doors
            access_settings = candidate_access
            selected_verify_ssl = verify_ssl
            break

        if client is None or door_settings is None or access_settings is None:
            raise GrandstreamConnectionError("No working HTTP or HTTPS endpoint found")

        data = dict(user_input)
        data[CONF_USE_SSL] = access_settings.use_ssl
        data[CONF_VERIFY_SSL] = access_settings.use_ssl and selected_verify_ssl
        data[CONF_PORT] = access_settings.web_port
        data[CONF_RTSP_PORT] = access_settings.rtsp_port
        if access_settings.rtsp_password:
            data[CONF_RTSP_PASSWORD] = access_settings.rtsp_password
        data[CONF_ENABLE_DOOR_2] = door_settings.door_2_enabled
        if door_settings.doorbell_call_number:
            data[CONF_DOORBELL_CALL_NUMBER] = door_settings.doorbell_call_number
        if door_settings.remote_pin:
            data[CONF_REMOTE_PIN] = door_settings.remote_pin
        if door_settings.remote_pin_2:
            data[CONF_REMOTE_PIN_2] = door_settings.remote_pin_2

        missing = []
        if not data.get(CONF_REMOTE_PIN):
            missing.append(CONF_REMOTE_PIN)
        if door_settings.door_2_enabled and not data.get(CONF_REMOTE_PIN_2):
            missing.append(CONF_REMOTE_PIN_2)
        if missing:
            self._pending_data = data
            self._missing_pins = tuple(missing)
            return await self.async_step_pins()

        return await self._create_entry(data)

    async def _create_entry(self, data: dict[str, Any]):
        """Create an entry after credentials and door settings are complete."""
        unique_id = self.unique_id or data[CONF_HOST].lower()
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: data[CONF_HOST]})
        if not data[CONF_ENABLE_DOOR_2]:
            data.pop(CONF_REMOTE_PIN_2, None)
        data[CONF_WEBHOOK_ID] = secrets.token_hex(32)
        return self.async_create_entry(title=data[CONF_NAME], data=data)

    async def async_step_user(self, user_input=None):
        """Collect and validate device details."""
        errors = {}
        if user_input is not None:
            try:
                return await self._validate_and_create(user_input)
            except GrandstreamAuthError:
                errors["base"] = "invalid_auth"
            except GrandstreamConnectionError:
                self._pending_connection_data = dict(user_input)
                return await self.async_step_connection()
        return self.async_show_form(
            step_id="user", data_schema=self._schema(), errors=errors
        )

    async def async_step_connection(self, user_input=None):
        """Allow a custom endpoint when automatic detection cannot connect."""
        if self._pending_connection_data is None:
            return self.async_abort(reason="discovery_error")
        errors = {}
        if user_input is not None:
            merged = {**self._pending_connection_data, **user_input}
            try:
                return await self._validate_and_create(merged)
            except GrandstreamAuthError:
                errors["base"] = "invalid_auth"
            except GrandstreamConnectionError:
                errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="connection",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USE_SSL, default=True): bool,
                    vol.Required(CONF_VERIFY_SSL, default=False): bool,
                    vol.Required(CONF_PORT, default=443): int,
                }
            ),
            errors=errors,
        )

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
                return await self._validate_and_create(merged)
            except GrandstreamAuthError:
                errors["base"] = "invalid_auth"
            except GrandstreamConnectionError:
                errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default="admin"): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="zeroconf_confirm", data_schema=schema, errors=errors
        )

    async def async_step_pins(self, user_input=None):
        """Request only PIN values hidden by the device firmware."""
        if self._pending_data is None:
            return self.async_abort(reason="discovery_error")
        if user_input is not None:
            data = {**self._pending_data, **user_input}
            return await self._create_entry(data)

        schema = {vol.Required(key): str for key in self._missing_pins}
        return self.async_show_form(step_id="pins", data_schema=vol.Schema(schema))


class GrandstreamGDSOptionsFlow(config_entries.OptionsFlow):
    """Configure the GDS integration and global incoming-call popup."""

    async def async_step_init(self, user_input=None):
        """Open the options menu."""
        return await self.async_step_options_menu(user_input)

    async def async_step_options_menu(self, user_input=None):
        """Show the options sections."""
        french = self.hass.config.language.lower().startswith("fr")
        return self.async_show_menu(
            step_id="options_menu",
            menu_options={
                "snapshots": "Captures sur événements" if french else "Event snapshots",
                "sip": "Serveur SIP direct" if french else "Direct SIP server",
                "snmp": "Supervision SNMP" if french else "SNMP monitoring",
                "popup": "Fenêtre d’appel" if french else "Incoming-call popup",
            },
        )

    def _save_options(self, user_input):
        """Merge one options section without discarding the others."""
        return self.async_create_entry(
            title="", data={**self.config_entry.options, **user_input}
        )

    async def async_step_snapshots(self, user_input=None):
        """Manage event snapshot options."""
        if user_input is not None:
            return self._save_options(user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="snapshots",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SNAPSHOT_DOORBELL,
                        default=options.get(CONF_SNAPSHOT_DOORBELL, False),
                    ): bool,
                    vol.Required(
                        CONF_SNAPSHOT_DOOR_OPENING,
                        default=options.get(CONF_SNAPSHOT_DOOR_OPENING, False),
                    ): bool,
                    vol.Required(
                        CONF_SNAPSHOT_CALL,
                        default=options.get(CONF_SNAPSHOT_CALL, False),
                    ): bool,
                    vol.Required(
                        CONF_SNAPSHOT_MOTION,
                        default=options.get(CONF_SNAPSHOT_MOTION, False),
                    ): bool,
                    vol.Required(
                        CONF_SNAPSHOT_ALARM,
                        default=options.get(CONF_SNAPSHOT_ALARM, False),
                    ): bool,
                }
            ),
        )

    async def async_step_sip(self, user_input=None):
        """Manage the direct SIP server options."""
        errors = {}
        if user_input is not None:
            if user_input.get(CONF_SIP_AUTH_ENABLED) and (
                not user_input.get(CONF_SIP_AUTH_USERNAME, "").strip()
                or not user_input.get(CONF_SIP_AUTH_PASSWORD, "")
            ):
                errors["base"] = "sip_auth_credentials_required"
            else:
                return self._save_options(user_input)

        options = self.config_entry.options
        values = user_input or options
        return self.async_show_form(
            step_id="sip",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DIRECT_SIP_ENABLED,
                        default=values.get(CONF_DIRECT_SIP_ENABLED, False),
                    ): bool,
                    vol.Required(
                        CONF_SIP_BIND_ADDRESS,
                        default=values.get(CONF_SIP_BIND_ADDRESS, "0.0.0.0"),
                    ): str,
                    vol.Required(
                        CONF_SIP_PORT,
                        default=values.get(CONF_SIP_PORT, 5060),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                    vol.Optional(
                        CONF_SIP_BROADCAST_NUMBER,
                        default=values.get(CONF_SIP_BROADCAST_NUMBER, ""),
                    ): str,
                    vol.Required(
                        CONF_SIP_AUTH_ENABLED,
                        default=values.get(CONF_SIP_AUTH_ENABLED, False),
                    ): bool,
                    vol.Optional(
                        CONF_SIP_AUTH_USERNAME,
                        default=values.get(CONF_SIP_AUTH_USERNAME, ""),
                    ): str,
                    vol.Optional(
                        CONF_SIP_AUTH_PASSWORD,
                        default=values.get(CONF_SIP_AUTH_PASSWORD, ""),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
            ),
        )

    async def async_step_snmp(self, user_input=None):
        """Manage SNMP monitoring options."""
        if user_input is not None:
            return self._save_options(user_input)

        options = self.config_entry.options
        return self.async_show_form(
            step_id="snmp",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SNMP_ENABLED,
                        default=options.get(CONF_SNMP_ENABLED, False),
                    ): bool,
                    vol.Optional(
                        CONF_SNMP_COMMUNITY,
                        default=options.get(CONF_SNMP_COMMUNITY, ""),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                    vol.Required(
                        CONF_SNMP_PORT,
                        default=options.get(CONF_SNMP_PORT, 161),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                }
            ),
        )

    async def async_step_popup(self, user_input=None):
        """Show the incoming-call popup sections."""
        french = self.hass.config.language.lower().startswith("fr")
        return self.async_show_menu(
            step_id="popup",
            menu_options={
                "popup_appearance": (
                    "Comportement, apparence et sonnerie"
                    if french
                    else "Behavior, appearance and ringtone"
                ),
                "popup_advanced": (
                    "Entités utilisées — surcharge facultative"
                    if french
                    else "Entities used — optional overrides"
                ),
            },
        )

    async def async_step_popup_appearance(self, user_input=None):
        """Manage the integration-level incoming-call popup appearance."""
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )

        options = self.config_entry.options
        return self.async_show_form(
            step_id="popup_appearance",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INCOMING_POPUP_ENABLED,
                        default=options.get(CONF_INCOMING_POPUP_ENABLED, False),
                    ): bool,
                    vol.Optional(
                        CONF_INCOMING_POPUP_CALLED_NUMBERS,
                        default=options.get(CONF_INCOMING_POPUP_CALLED_NUMBERS, ""),
                    ): str,
                    vol.Required(
                        CONF_POPUP_CAMERA_STREAM,
                        default=options.get(CONF_POPUP_CAMERA_STREAM, "4"),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": "0", "label": "Stream 1 — high resolution"},
                                {"value": "4", "label": "Stream 2 — medium resolution"},
                                {"value": "8", "label": "Stream 3 — low resolution"},
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_POPUP_RINGTONE_ENABLED,
                        default=options.get(CONF_POPUP_RINGTONE_ENABLED, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_RINGTONE_SOUND,
                        default=options.get(CONF_POPUP_RINGTONE_SOUND, "ding_dong"),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=["ding_dong", "classic", "chime", "soft"],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                            translation_key="popup_ringtone_sound",
                        )
                    ),
                    vol.Required(
                        CONF_POPUP_RINGTONE_VOLUME,
                        default=options.get(CONF_POPUP_RINGTONE_VOLUME, 60),
                    ): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
                    vol.Required(
                        CONF_POPUP_RINGTONE_REPEAT,
                        default=options.get(CONF_POPUP_RINGTONE_REPEAT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_HIDE_WHEN_CARD_VISIBLE,
                        default=options.get(CONF_POPUP_HIDE_WHEN_CARD_VISIBLE, True),
                    ): bool,
                    vol.Optional(
                        CONF_POPUP_DOOR_1_LABEL,
                        default=options.get(CONF_POPUP_DOOR_1_LABEL, "Ouvrir la porte"),
                    ): str,
                    vol.Optional(
                        CONF_POPUP_DOOR_2_LABEL,
                        default=options.get(CONF_POPUP_DOOR_2_LABEL, "Ouvrir la porte 2"),
                    ): str,
                    vol.Optional(
                        CONF_POPUP_DOOR_1_ICON,
                        default=options.get(CONF_POPUP_DOOR_1_ICON, "mdi:door-open"),
                    ): selector.IconSelector(),
                    vol.Optional(
                        CONF_POPUP_DOOR_2_ICON,
                        default=options.get(CONF_POPUP_DOOR_2_ICON, "mdi:door-open"),
                    ): selector.IconSelector(),
                    vol.Optional(
                        CONF_POPUP_ANSWER_ICON,
                        default=options.get(CONF_POPUP_ANSWER_ICON, "mdi:phone"),
                    ): selector.IconSelector(),
                    vol.Optional(
                        CONF_POPUP_HANGUP_ICON,
                        default=options.get(CONF_POPUP_HANGUP_ICON, "mdi:phone-hangup"),
                    ): selector.IconSelector(),
                    vol.Optional(
                        CONF_POPUP_MICROPHONE_ICON,
                        default=options.get(CONF_POPUP_MICROPHONE_ICON, "mdi:microphone"),
                    ): selector.IconSelector(),
                    vol.Optional(
                        CONF_POPUP_MUTE_ICON,
                        default=options.get(CONF_POPUP_MUTE_ICON, "mdi:volume-off"),
                    ): selector.IconSelector(),
                    vol.Required(
                        CONF_POPUP_ANSWER_SHOW_TEXT,
                        default=options.get(CONF_POPUP_ANSWER_SHOW_TEXT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_HANGUP_SHOW_TEXT,
                        default=options.get(CONF_POPUP_HANGUP_SHOW_TEXT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_MICROPHONE_SHOW_TEXT,
                        default=options.get(CONF_POPUP_MICROPHONE_SHOW_TEXT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_MUTE_SHOW_TEXT,
                        default=options.get(CONF_POPUP_MUTE_SHOW_TEXT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_DOOR_1_SHOW_TEXT,
                        default=options.get(CONF_POPUP_DOOR_1_SHOW_TEXT, True),
                    ): bool,
                    vol.Required(
                        CONF_POPUP_DOOR_2_SHOW_TEXT,
                        default=options.get(CONF_POPUP_DOOR_2_SHOW_TEXT, True),
                    ): bool,
                }
            ),
        )

    async def async_step_popup_advanced(self, user_input=None):
        """Manage optional entity and SIP overrides for the global popup."""
        if user_input is not None:
            cleaned = {key: value for key, value in user_input.items() if value}
            data = {**self.config_entry.options}
            for key in (
                CONF_POPUP_CAMERA_ENTITY,
                CONF_POPUP_DOOR_1_ENTITY,
                CONF_POPUP_DOOR_2_ENTITY,
                CONF_POPUP_RINGING_ENTITY,
                CONF_POPUP_CALLING_ENTITY,
                CONF_POPUP_SIP_ACCOUNT,
            ):
                data.pop(key, None)
            data.update(cleaned)
            return self.async_create_entry(title="", data=data)

        options = self.config_entry.options
        def optional_entity(key, domain):
            marker = vol.Optional(key)
            if options.get(key):
                marker = vol.Optional(key, default=options[key])
            return marker, selector.EntitySelector(
                selector.EntitySelectorConfig(domain=domain)
            )

        schema = dict(
            [
                optional_entity(CONF_POPUP_CAMERA_ENTITY, "camera"),
                optional_entity(CONF_POPUP_DOOR_1_ENTITY, "button"),
                optional_entity(CONF_POPUP_DOOR_2_ENTITY, "button"),
                optional_entity(CONF_POPUP_RINGING_ENTITY, "binary_sensor"),
                optional_entity(CONF_POPUP_CALLING_ENTITY, "binary_sensor"),
            ]
        )
        sip_marker = vol.Optional(CONF_POPUP_SIP_ACCOUNT)
        if options.get(CONF_POPUP_SIP_ACCOUNT):
            sip_marker = vol.Optional(
                CONF_POPUP_SIP_ACCOUNT, default=options[CONF_POPUP_SIP_ACCOUNT]
            )
        schema[sip_marker] = str
        return self.async_show_form(
            step_id="popup_advanced", data_schema=vol.Schema(schema)
        )
