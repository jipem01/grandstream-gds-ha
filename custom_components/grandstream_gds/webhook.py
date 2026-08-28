"""Webhook receiver for Grandstream GDS events."""

from aiohttp import web

from homeassistant.components import webhook
from .const import CONF_WEBHOOK_ID, DATA_EVENT_CALLBACKS, DOMAIN, EVENT_GDS
from .snapshot import async_capture_event_snapshot


def async_register_webhook(hass, entry) -> None:
    """Register a local webhook for a config entry."""
    webhook.async_register(
        hass,
        DOMAIN,
        f"Grandstream GDS ({entry.title})",
        entry.data[CONF_WEBHOOK_ID],
        _handle_webhook,
        allowed_methods=("GET", "POST"),
        local_only=True,
    )


def async_unregister_webhook(hass, entry) -> None:
    """Unregister the entry webhook."""
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])


async def _handle_webhook(hass, webhook_id, request):
    """Normalize a GDS GET, form POST, JSON POST, or raw payload."""
    if request.method == "GET":
        payload = dict(request.query)
    else:
        try:
            payload = await request.json()
        except (ValueError, TypeError):
            try:
                payload = dict(await request.post())
            except ValueError:
                payload = {"raw": await request.text()}
    entry = next(
        (
            item
            for item in hass.config_entries.async_entries(DOMAIN)
            if item.data.get(CONF_WEBHOOK_ID) == webhook_id
        ),
        None,
    )
    if entry is None:
        return web.Response(status=404)
    # The webhook ID grants access to this endpoint and must not be exposed in
    # entity attributes or on the Home Assistant event bus.
    event_data = {"config_entry_id": entry.entry_id, **payload}
    callbacks = (
        hass.data.get(DOMAIN, {})
        .get(DATA_EVENT_CALLBACKS, {})
        .get(entry.entry_id, set())
    )
    for callback in tuple(callbacks):
        callback(event_data)
    hass.bus.async_fire(EVENT_GDS, event_data)
    hass.async_create_task(
        async_capture_event_snapshot(hass, entry, event_data),
        f"Capture Grandstream GDS event snapshot for {entry.title}",
    )
    return web.Response(text="OK")
