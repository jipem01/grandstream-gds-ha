"""Grandstream GDS37xx integration."""

from __future__ import annotations

import base64
import binascii
import asyncio
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
from datetime import datetime
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import get_url
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.components.lovelace.resources import ResourceStorageCollection

from .api import GrandstreamError, GrandstreamGDSClient
from .const import (
    CONF_DOORBELL_CALL_NUMBER,
    CONF_DIRECT_SIP_ENABLED,
    CONF_REMOTE_PIN,
    CONF_USE_SSL,
    CONF_VERIFY_SSL,
    CONF_WEBHOOK_ID,
    DATA_EVENT_CALLBACKS,
    DATA_COORDINATORS,
    DATA_SIP_SERVERS,
    DATA_CALL_OWNERS,
    DATA_SIP_CLIENTS,
    DOMAIN,
    PLATFORMS,
    CONF_SIP_BIND_ADDRESS,
    CONF_SIP_AUTH_ENABLED,
    CONF_SIP_AUTH_PASSWORD,
    CONF_SIP_AUTH_USERNAME,
    CONF_SIP_BROADCAST_NUMBER,
    CONF_SIP_PORT,
    CONF_SNMP_COMMUNITY,
    CONF_SNMP_ENABLED,
    CONF_SNMP_PORT,
    DATA_SNMP_DISCOVERY,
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
)
from .coordinator import GrandstreamStatusCoordinator
from .sip import DirectSipProtocol
from .snmp import async_discover_snmp
from .snapshot import async_capture_event_snapshot
from .webhook import async_register_webhook, async_unregister_webhook

GrandstreamConfigEntry = ConfigEntry[GrandstreamGDSClient]

FRONTEND_URL = "/grandstream_gds/grandstream-gds-intercom.js?v=53"
FRONTEND_URL_BASE = "/grandstream_gds/grandstream-gds-intercom.js"
FRONTEND_LOADER_URL = "/grandstream_gds/grandstream-gds-loader.js?v=53"


async def _async_register_lovelace_resource(hass: HomeAssistant) -> bool:
    """Persist the card module in Lovelace storage when storage mode is used."""
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None:
        return False
    resources = lovelace.resources
    await resources.async_get_info()
    matching = [
        item
        for item in resources.async_items()
        if item.get("url", "").split("?", 1)[0] == FRONTEND_URL_BASE
    ]
    if not isinstance(resources, ResourceStorageCollection):
        return False
    if matching:
        for current in matching:
            if current.get("url") != FRONTEND_URL or current.get("type") != "module":
                await resources.async_update_item(
                    current["id"], {"res_type": "module", "url": FRONTEND_URL}
                )
        return True
    await resources.async_create_item(
        {"res_type": "module", "url": FRONTEND_URL}
    )
    return True


@websocket_api.websocket_command(
    {
        vol.Required("type"): "grandstream_gds/audio_subscribe",
        vol.Required("config_entry_id"): str,
        vol.Optional("client_id"): str,
    }
)
@websocket_api.async_response
async def websocket_audio_subscribe(hass, connection, msg) -> None:
    """Stream G.711 payloads over Home Assistant's authenticated WebSocket."""
    owner = hass.data.get(DOMAIN, {}).get(DATA_CALL_OWNERS, {}).get(
        msg["config_entry_id"]
    )
    if owner is not None and msg.get("client_id") != owner:
        connection.send_error(msg["id"], "not_owner", "Call controlled by another client")
        return
    server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(
        msg["config_entry_id"]
    )
    if server is None or server[1].rtp_protocol is None:
        connection.send_error(msg["id"], "not_active", "No active RTP call")
        return

    def forward_audio(payload: bytes) -> None:
        connection.send_event(
            msg["id"],
            {
                "codec": server[1].audio_offer.codec,
                "audio": base64.b64encode(payload).decode("ascii"),
            },
        )

    unsubscribe = server[1].add_media_callback(forward_audio)
    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "grandstream_gds/audio_send",
        vol.Required("config_entry_id"): str,
        vol.Required("audio"): str,
        vol.Optional("client_id"): str,
    }
)
@websocket_api.async_response
async def websocket_audio_send(hass, connection, msg) -> None:
    """Send one browser-produced G.711 block to the active GDS RTP call."""
    owner = hass.data.get(DOMAIN, {}).get(DATA_CALL_OWNERS, {}).get(
        msg["config_entry_id"]
    )
    if owner is not None and msg.get("client_id") != owner:
        connection.send_error(msg["id"], "not_owner", "Call controlled by another client")
        return
    server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(
        msg["config_entry_id"]
    )
    if server is None or server[1].rtp_protocol is None or server[1].audio_offer is None:
        connection.send_error(msg["id"], "not_active", "No active RTP call")
        return
    try:
        payload = base64.b64decode(msg["audio"], validate=True)
    except (binascii.Error, ValueError):
        connection.send_error(msg["id"], "invalid_audio", "Audio is not valid base64")
        return
    if not payload or len(payload) > 1600:
        connection.send_error(msg["id"], "invalid_audio", "Invalid audio block length")
        return
    server[1].rtp_protocol.send_audio_payload(
        server[1].audio_offer.payload_type, payload
    )
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): "grandstream_gds/list_entries"}
)
@websocket_api.async_response
async def websocket_list_entries(hass, connection, msg) -> None:
    """Return safe card defaults for configured Grandstream entries."""
    registry = er.async_get(hass)
    results = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        entities = {
            item.unique_id: item.entity_id
            for item in registry.entities.values()
            if item.config_entry_id == entry.entry_id
        }
        popup_stream = str(entry.options.get(CONF_POPUP_CAMERA_STREAM, "4"))
        show_popup_text = entry.options.get(CONF_POPUP_SHOW_BUTTON_TEXT, True)
        results.append(
            {
                "config_entry_id": entry.entry_id,
                "title": entry.title,
                "camera_entity": entry.options.get(CONF_POPUP_CAMERA_ENTITY)
                or entities.get(
                    f"{entry.entry_id}_camera_stream_{popup_stream}"
                )
                or entities.get(f"{entry.entry_id}_camera_stream_4")
                or entities.get(f"{entry.entry_id}_camera_stream_0"),
                "door_button_entity": entry.options.get(CONF_POPUP_DOOR_1_ENTITY)
                or entities.get(f"{entry.entry_id}_open_door_1"),
                "door_button_entity_2": entry.options.get(CONF_POPUP_DOOR_2_ENTITY)
                or entities.get(f"{entry.entry_id}_open_door_2"),
                "ringing_entity": entry.options.get(CONF_POPUP_RINGING_ENTITY)
                or entities.get(f"{entry.entry_id}_ringing"),
                "calling_entity": entry.options.get(CONF_POPUP_CALLING_ENTITY)
                or entities.get(f"{entry.entry_id}_calling"),
                "outgoing_destination": entry.data.get(CONF_DOORBELL_CALL_NUMBER),
                "sip_account": entry.options.get(CONF_POPUP_SIP_ACCOUNT),
                "incoming_presentation": (
                    "popup"
                    if entry.options.get(CONF_INCOMING_POPUP_ENABLED, False)
                    else "none"
                ),
                "called_numbers": [
                    number.strip()
                    for number in entry.options.get(
                        CONF_INCOMING_POPUP_CALLED_NUMBERS, ""
                    ).split(",")
                    if number.strip()
                ],
                "ringtone_enabled": entry.options.get(
                    CONF_POPUP_RINGTONE_ENABLED, True
                ),
                "ringtone_sound": entry.options.get(
                    CONF_POPUP_RINGTONE_SOUND, "ding_dong"
                ),
                "ringtone_volume": entry.options.get(
                    CONF_POPUP_RINGTONE_VOLUME, 60
                ) / 100,
                "ringtone_repeat": entry.options.get(
                    CONF_POPUP_RINGTONE_REPEAT, True
                ),
                "door_1_label": entry.options.get(
                    CONF_POPUP_DOOR_1_LABEL, "Ouvrir la porte"
                ),
                "door_2_label": entry.options.get(
                    CONF_POPUP_DOOR_2_LABEL, "Ouvrir la porte 2"
                ),
                "door_1_icon": entry.options.get(
                    CONF_POPUP_DOOR_1_ICON, "mdi:door-open"
                ),
                "door_2_icon": entry.options.get(
                    CONF_POPUP_DOOR_2_ICON, "mdi:door-open"
                ),
                "answer_icon": entry.options.get(CONF_POPUP_ANSWER_ICON, "mdi:phone"),
                "hangup_icon": entry.options.get(
                    CONF_POPUP_HANGUP_ICON, "mdi:phone-hangup"
                ),
                "microphone_icon": entry.options.get(
                    CONF_POPUP_MICROPHONE_ICON, "mdi:microphone"
                ),
                "mute_icon": entry.options.get(
                    CONF_POPUP_MUTE_ICON, "mdi:volume-off"
                ),
                "answer_show_text": entry.options.get(
                    CONF_POPUP_ANSWER_SHOW_TEXT, show_popup_text
                ),
                "hangup_show_text": entry.options.get(
                    CONF_POPUP_HANGUP_SHOW_TEXT, show_popup_text
                ),
                "microphone_show_text": entry.options.get(
                    CONF_POPUP_MICROPHONE_SHOW_TEXT, show_popup_text
                ),
                "mute_show_text": entry.options.get(
                    CONF_POPUP_MUTE_SHOW_TEXT, show_popup_text
                ),
                "door_1_show_text": entry.options.get(
                    CONF_POPUP_DOOR_1_SHOW_TEXT, show_popup_text
                ),
                "door_2_show_text": entry.options.get(
                    CONF_POPUP_DOOR_2_SHOW_TEXT, show_popup_text
                ),
                "popup_hide_when_card_visible": entry.options.get(
                    CONF_POPUP_HIDE_WHEN_CARD_VISIBLE, True
                ),
            }
        )
    connection.send_result(msg["id"], results)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "grandstream_gds/register_client_routes",
        vol.Required("config_entry_id"): str,
        vol.Required("client_id"): str,
        vol.Required("accepts_all"): bool,
        vol.Required("called_numbers"): [str],
    }
)
@websocket_api.async_response
async def websocket_register_client_routes(hass, connection, msg) -> None:
    """Keep the reachable SIP destinations for one browser connection."""
    entry = hass.config_entries.async_get_entry(msg["config_entry_id"])
    if entry is None or entry.domain != DOMAIN:
        connection.send_error(msg["id"], "not_found", "Grandstream entry not found")
        return
    clients = hass.data[DOMAIN][DATA_SIP_CLIENTS].setdefault(entry.entry_id, {})
    key = (id(connection), msg["id"])
    clients[key] = {
        "client_id": msg["client_id"],
        "accepts_all": msg["accepts_all"],
        "called_numbers": frozenset(msg["called_numbers"]),
    }

    def unsubscribe() -> None:
        clients.pop(key, None)

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up integration-level actions."""

    hass.data.setdefault(DOMAIN, {}).setdefault(DATA_EVENT_CALLBACKS, {})
    hass.data.setdefault(DOMAIN, {}).setdefault(DATA_CALL_OWNERS, {})
    hass.data.setdefault(DOMAIN, {}).setdefault(DATA_SIP_CLIENTS, {})
    websocket_api.async_register_command(hass, websocket_audio_subscribe)
    websocket_api.async_register_command(hass, websocket_audio_send)
    websocket_api.async_register_command(hass, websocket_list_entries)
    websocket_api.async_register_command(hass, websocket_register_client_routes)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                "/grandstream_gds/grandstream-gds-intercom.js",
                str(Path(__file__).parent / "frontend" / "grandstream-gds-intercom.js"),
                cache_headers=False,
            ),
            StaticPathConfig(
                "/grandstream_gds/grandstream-gds-loader.js",
                str(Path(__file__).parent / "frontend" / "grandstream-gds-loader.js"),
                cache_headers=False,
            ),
        ]
    )
    await _async_register_lovelace_resource(hass)
    # Home Assistant may defer Lovelace resources until their card is first rendered.
    # A separate tiny loader starts the global call presenter on every frontend page;
    # its dynamic import is deduplicated with the same versioned module resource.
    frontend.add_extra_js_url(hass, FRONTEND_LOADER_URL)

    async def configure_notifications(call: ServiceCall) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.runtime_data is None:
            raise ServiceValidationError("Grandstream GDS config entry not found")
        base_url = call.data.get("base_url") or get_url(hass, prefer_external=False)
        webhook_url = urljoin(base_url.rstrip("/") + "/", f"api/webhook/{entry.data[CONF_WEBHOOK_ID]}")
        await entry.runtime_data.configure_event_notifications(webhook_url)
        default_call_number = call.data.get("default_call_number")
        if default_call_number:
            effective_number = (
                await entry.runtime_data.configure_doorbell_call_number_if_empty(
                    default_call_number
                )
            )
            if entry.data.get(CONF_DOORBELL_CALL_NUMBER) != effective_number:
                hass.config_entries.async_update_entry(
                    entry,
                    data={**entry.data, CONF_DOORBELL_CALL_NUMBER: effective_number},
                )

    def get_entry(call: ServiceCall) -> GrandstreamConfigEntry:
        """Return the configured GDS selected by an action call."""
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.runtime_data is None:
            raise ServiceValidationError("Grandstream GDS config entry not found")
        return entry

    def claim_call(entry: GrandstreamConfigEntry, call: ServiceCall) -> str | None:
        """Assign the call to the first browser client that answers or starts it."""
        client_id = call.data.get("client_id")
        if not client_id:
            return None
        owners = hass.data[DOMAIN][DATA_CALL_OWNERS]
        owner = owners.get(entry.entry_id)
        if owner is not None and owner != client_id:
            raise ServiceValidationError("This call is controlled by another client")
        owners[entry.entry_id] = client_id
        return client_id

    def validate_call_owner(entry: GrandstreamConfigEntry, call: ServiceCall) -> None:
        """Reject a browser hang-up when another browser owns the call."""
        client_id = call.data.get("client_id")
        if not client_id:
            return
        owner = hass.data[DOMAIN][DATA_CALL_OWNERS].get(entry.entry_id)
        if owner is not None and owner != client_id:
            raise ServiceValidationError("This call is controlled by another client")

    def release_call_owner(entry: GrandstreamConfigEntry) -> None:
        hass.data[DOMAIN][DATA_CALL_OWNERS].pop(entry.entry_id, None)

    async def start_call(call: ServiceCall) -> None:
        """Call the registered GDS SIP Contact directly from Home Assistant."""
        entry = get_entry(call)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
        if server is None:
            raise ServiceValidationError("The direct SIP listener is not enabled")
        claimed_by = claim_call(entry, call)
        try:
            await server[1].start_outgoing_call(call.data.get("contact_user"))
        except ValueError as err:
            if "(486)" not in str(err) or server[1].diagnostics()["active_call"]:
                if claimed_by:
                    release_call_owner(entry)
                raise ServiceValidationError(str(err)) from None
            # Some GDS firmware releases briefly keep the line busy after their own
            # BYE. Retry once after the remote dialog has had time to settle.
            await asyncio.sleep(1.5)
            try:
                await server[1].start_outgoing_call(call.data.get("contact_user"))
            except ValueError as retry_err:
                if claimed_by:
                    release_call_owner(entry)
                raise ServiceValidationError(str(retry_err)) from None
        except Exception:
            if claimed_by:
                release_call_owner(entry)
            raise

    async def hangup_call(call: ServiceCall) -> None:
        """End the current direct SIP call."""
        entry = get_entry(call)
        validate_call_owner(entry, call)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
        sip_hung_up = server is not None and server[1].hangup()
        # BYE is authoritative in both call directions. Keep the HTTP command only as
        # a best-effort firmware safety net, never as a reason to fail the card action.
        try:
            await entry.runtime_data.hangup_call()
        except GrandstreamError:
            pass
        if not sip_hung_up:
            _notify_entry_callbacks(hass, entry, "Call ended")
        release_call_owner(entry)

    async def reject_call(call: ServiceCall) -> None:
        """Reject an incoming direct SIP call."""
        entry = get_entry(call)
        validate_call_owner(entry, call)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
        if server is None or not server[1].reject():
            # The card state can lag a completed CANCEL/BYE by one frontend update.
            # Treat an already-ended call as the requested final state.
            release_call_owner(entry)
            return
        release_call_owner(entry)

    async def answer_call(call: ServiceCall) -> None:
        """Answer an incoming direct SIP call and negotiate its RTP audio."""
        entry = get_entry(call)
        claimed_by = claim_call(entry, call)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
        if server is None or not await server[1].answer():
            if claimed_by:
                release_call_owner(entry)
            raise ServiceValidationError("No unanswered incoming SIP call")

    async def send_test_tone(call: ServiceCall) -> None:
        """Send a short RTP tone to the active GDS call."""
        entry = get_entry(call)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
        if server is None or not await server[1].send_test_tone(
            call.data.get("duration", 2.0)
        ):
            raise ServiceValidationError("No answered SIP call with active RTP audio")

    async def configure_time(call: ServiceCall) -> None:
        """Synchronize NTP and civil-time settings with Home Assistant."""
        entry = get_entry(call)
        timezone_code, has_dst = _grandstream_timezone(hass.config.time_zone)
        await entry.runtime_data.configure_time(
            ntp_server=call.data.get("ntp_server", "pool.ntp.org"),
            timezone_code=call.data.get("timezone_code", timezone_code),
            daylight_saving=call.data.get("daylight_saving", has_dst),
            update_interval=call.data.get("update_interval", 1440),
            daylight_saving_rule=call.data.get("daylight_saving_rule"),
        )

    hass.services.async_register(
        DOMAIN,
        "configure_event_notifications",
        configure_notifications,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("base_url"): cv.url,
                vol.Optional("default_call_number"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "start_call",
        start_call,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("contact_user"): cv.string,
                vol.Optional("client_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "hangup_call",
        hangup_call,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("client_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "reject_call",
        reject_call,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("client_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "answer_call",
        answer_call,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("client_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "send_test_tone",
        send_test_tone,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("duration"): vol.All(
                    vol.Coerce(float), vol.Range(min=0.2, max=60.0)
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "configure_time",
        configure_time,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("ntp_server"): cv.string,
                vol.Optional("timezone_code"): vol.All(vol.Coerce(int), vol.In(tuple(range(39)) + (39, 55, 56))),
                vol.Optional("daylight_saving"): cv.boolean,
                vol.Optional("daylight_saving_rule"): cv.string,
                vol.Optional("update_interval"): vol.All(vol.Coerce(int), vol.Range(min=60, max=1440)),
            }
        ),
    )
    return True


def _grandstream_timezone(timezone_name: str) -> tuple[int, bool]:
    """Map the HA IANA zone to the closest documented GDS zone code."""
    zone = ZoneInfo(timezone_name)
    year = datetime.now(zone).year
    offsets = {
        int((datetime(year, month, 1, tzinfo=zone).utcoffset().total_seconds()) // 60)
        for month in (1, 7)
    }
    standard_offset = min(offsets)
    codes = {
        -720: 1, -660: 2, -600: 3, -540: 4, -480: 5, -420: 6,
        -360: 7, -300: 9, -270: 55, -240: 12, -210: 39, -180: 13,
        -120: 14, -60: 15, 0: 16, 60: 17, 120: 18, 180: 23,
        210: 25, 240: 26, 270: 27, 300: 28, 330: 29, 360: 30,
        420: 31, 480: 32, 540: 33, 570: 34, 600: 36, 660: 37,
        720: 38, 780: 56,
    }
    return codes.get(standard_offset, 16), len(offsets) > 1


def _notify_entry_callbacks(
    hass, entry, event_name: str, details: dict[str, Any] | None = None
) -> None:
    """Publish a locally requested call transition to subscribed entities."""
    payload = {
        "config_entry_id": entry.entry_id,
        "event": event_name,
        "source": "service",
        **(details or {}),
    }
    callbacks = (
        hass.data.get(DOMAIN, {})
        .get(DATA_EVENT_CALLBACKS, {})
        .get(entry.entry_id, set())
    )
    for callback in tuple(callbacks):
        callback(payload)
    hass.bus.async_fire("grandstream_gds_event", payload)
    hass.async_create_task(
        async_capture_event_snapshot(hass, entry, payload),
        f"Capture Grandstream GDS local event snapshot for {entry.title}",
    )


async def async_setup_entry(hass: HomeAssistant, entry: GrandstreamConfigEntry) -> bool:
    """Set up a Grandstream GDS config entry."""
    entry.runtime_data = GrandstreamGDSClient(
        async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL]),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        port=entry.data[CONF_PORT],
        use_ssl=entry.data[CONF_USE_SSL],
        verify_ssl=entry.data[CONF_VERIFY_SSL],
    )
    try:
        door_settings = await entry.runtime_data.get_door_settings()
    except GrandstreamError:
        # This is optional enrichment for existing entries. A temporarily busy web
        # session must not prevent SIP, webhook, camera, and stored settings loading.
        door_settings = None
    try:
        sip_accounts = await entry.runtime_data.get_sip_accounts()
    except GrandstreamError:
        sip_accounts = []
    if door_settings is not None:
        if (
            door_settings.doorbell_call_number
            and entry.data.get(CONF_DOORBELL_CALL_NUMBER)
            != door_settings.doorbell_call_number
        ):
            hass.config_entries.async_update_entry(
                entry,
                data={
                    **entry.data,
                    CONF_DOORBELL_CALL_NUMBER: door_settings.doorbell_call_number,
                },
            )
    coordinator = GrandstreamStatusCoordinator(hass, entry)
    hass.data.setdefault(DOMAIN, {}).setdefault(DATA_COORDINATORS, {})[
        entry.entry_id
    ] = coordinator
    await coordinator.async_config_entry_first_refresh()
    async_register_webhook(hass, entry)
    if entry.options.get(CONF_SNMP_ENABLED, False):
        community = entry.options.get(CONF_SNMP_COMMUNITY)
        if community:
            hass.data.setdefault(DOMAIN, {}).setdefault(DATA_SNMP_DISCOVERY, {})[
                entry.entry_id
            ] = await async_discover_snmp(
                entry.data[CONF_HOST],
                community,
                entry.options.get(CONF_SNMP_PORT, 161),
            )
    if entry.options.get(CONF_DIRECT_SIP_ENABLED, False):
        registration_store = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.sip_registrations"
        )
        stored_registrations = await registration_store.async_load() or []

        def sip_state(phase: str, details: dict) -> None:
            labels = {
                "ringing": "Incoming call ringing",
                "calling": "SIP call connected",
                "ended": "Call ended",
            }
            if phase in ("ringing", "ended"):
                hass.data[DOMAIN][DATA_CALL_OWNERS].pop(entry.entry_id, None)
            _notify_entry_callbacks(hass, entry, labels[phase], details)

        def destination_available(called_number: str | None, broadcast: bool) -> bool:
            clients = hass.data[DOMAIN][DATA_SIP_CLIENTS].get(entry.entry_id, {})
            if broadcast:
                return bool(clients)
            return any(
                client["accepts_all"]
                or called_number in client["called_numbers"]
                for client in clients.values()
            )

        transport, protocol = await hass.loop.create_datagram_endpoint(
            lambda: DirectSipProtocol(
                sip_state,
                entry.runtime_data.hangup_call,
                entry.options.get(CONF_SIP_BROADCAST_NUMBER),
                entry.options.get(CONF_SIP_AUTH_USERNAME)
                if entry.options.get(CONF_SIP_AUTH_ENABLED, False)
                else None,
                entry.options.get(CONF_SIP_AUTH_PASSWORD)
                if entry.options.get(CONF_SIP_AUTH_ENABLED, False)
                else None,
                destination_available,
                [
                    (account.server, account.user_id)
                    for account in sip_accounts
                    if account.active and account.server and account.user_id
                ],
            ),
            local_addr=(
                entry.options.get(CONF_SIP_BIND_ADDRESS, "0.0.0.0"),
                entry.options.get(CONF_SIP_PORT, 5060),
            ),
        )
        hass.data.setdefault(DOMAIN, {}).setdefault(DATA_SIP_SERVERS, {})[
            entry.entry_id
        ] = (transport, protocol)
        protocol.restore_registrations(stored_registrations)

        def persist_registrations(registrations: list[dict[str, Any]]) -> None:
            hass.async_create_task(
                registration_store.async_save(registrations),
                f"Persist {entry.title} SIP registrations",
            )

        entry.async_on_unload(
            protocol.add_registration_callback(persist_registrations)
        )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GrandstreamConfigEntry) -> bool:
    """Unload a Grandstream GDS config entry."""
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        async_unregister_webhook(hass, entry)
        hass.data.get(DOMAIN, {}).get(DATA_COORDINATORS, {}).pop(entry.entry_id, None)
        server = hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).pop(
            entry.entry_id, None
        )
        if server:
            server[0].close()
        hass.data.get(DOMAIN, {}).get(DATA_SNMP_DISCOVERY, {}).pop(
            entry.entry_id, None
        )
        hass.data.get(DOMAIN, {}).get(DATA_CALL_OWNERS, {}).pop(
            entry.entry_id, None
        )
        return True
    return False


async def _async_options_updated(hass: HomeAssistant, entry: GrandstreamConfigEntry) -> None:
    """Reload listeners and snapshot options after an options change."""
    await hass.config_entries.async_reload(entry.entry_id)
