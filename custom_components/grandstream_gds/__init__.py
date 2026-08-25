"""Grandstream GDS37xx integration."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME, CONF_USE_SSL
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import get_url

from .api import GrandstreamGDSClient
from .const import (
    CONF_REMOTE_PIN,
    CONF_VERIFY_SSL,
    CONF_WEBHOOK_ID,
    DOMAIN,
    PLATFORMS,
)
from .webhook import async_register_webhook, async_unregister_webhook

type GrandstreamConfigEntry = ConfigEntry[GrandstreamGDSClient]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up integration-level actions."""

    async def configure_notifications(call: ServiceCall) -> None:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.runtime_data is None:
            raise ValueError("Grandstream GDS config entry not found")
        base_url = call.data.get("base_url") or get_url(hass, prefer_external=False)
        webhook_url = urljoin(base_url.rstrip("/") + "/", f"api/webhook/{entry.data[CONF_WEBHOOK_ID]}")
        await entry.runtime_data.configure_event_notifications(webhook_url)

    hass.services.async_register(
        DOMAIN,
        "configure_event_notifications",
        configure_notifications,
        schema=vol.Schema(
            {
                vol.Required("config_entry_id"): cv.string,
                vol.Optional("base_url"): cv.url,
            }
        ),
    )
    return True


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
    async_register_webhook(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GrandstreamConfigEntry) -> bool:
    """Unload a Grandstream GDS config entry."""
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        async_unregister_webhook(hass, entry)
        return True
    return False

