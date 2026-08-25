"""Webhook receiver for Grandstream GDS events."""

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import CONF_WEBHOOK_ID, DOMAIN, EVENT_GDS, SIGNAL_EVENT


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
    event_data = {"config_entry_id": entry.entry_id, "webhook_id": webhook_id, **payload}
    hass.bus.async_fire(EVENT_GDS, event_data)
    async_dispatcher_send(hass, SIGNAL_EVENT.format(entry_id=entry.entry_id), payload)
    return web.Response(text="OK")

