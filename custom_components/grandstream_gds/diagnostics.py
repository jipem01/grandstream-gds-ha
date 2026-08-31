"""Diagnostics support for Grandstream GDS37xx."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import GrandstreamConfigEntry
from .const import (
    CONF_REMOTE_PIN,
    CONF_REMOTE_PIN_2,
    CONF_RTSP_PASSWORD,
    CONF_SIP_AUTH_PASSWORD,
    CONF_WEBHOOK_ID,
    CONF_SNMP_COMMUNITY,
    DATA_COORDINATORS,
    DATA_SIP_SERVERS,
    DATA_SIP_CLIENTS,
    DATA_SNMP_DISCOVERY,
    DOMAIN,
)
from .models import profile_for_model

TO_REDACT = {
    "password",
    CONF_REMOTE_PIN,
    CONF_REMOTE_PIN_2,
    CONF_RTSP_PASSWORD,
    CONF_WEBHOOK_ID,
    CONF_SNMP_COMMUNITY,
    CONF_SIP_AUTH_PASSWORD,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GrandstreamConfigEntry
) -> dict[str, Any]:
    """Return safe diagnostics for a Grandstream config entry."""
    sip_server = (
        hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id)
    )
    sip_listener = {"listening": False}
    if sip_server:
        _transport, protocol = sip_server
        sip_listener = protocol.diagnostics()
    sip_clients = hass.data.get(DOMAIN, {}).get(DATA_SIP_CLIENTS, {}).get(
        entry.entry_id, {}
    )
    sip_listener["connected_browser_clients"] = len(sip_clients)
    sip_listener["browser_routes"] = {
        "accepts_all": any(item["accepts_all"] for item in sip_clients.values()),
        "called_numbers": sorted(
            {
                number
                for item in sip_clients.values()
                for number in item["called_numbers"]
            }
        ),
    }
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_COORDINATORS, {}).get(
        entry.entry_id
    )
    model = coordinator.data.model if coordinator and coordinator.data else None

    return {
        "config_entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "client": {
            "base_url": entry.runtime_data.base_url,
            "sysinfo": entry.runtime_data.last_system_info,
        },
        "model_profile": profile_for_model(model).diagnostics(),
        "snmp_discovery": hass.data.get(DOMAIN, {})
        .get(DATA_SNMP_DISCOVERY, {})
        .get(entry.entry_id, {}),
        "sip_listener": sip_listener,
    }
