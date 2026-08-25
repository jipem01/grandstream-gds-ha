"""Event sensor for Grandstream GDS37xx."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import GrandstreamConfigEntry
from .const import SIGNAL_EVENT
from .entity import GrandstreamEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the last-event sensor."""
    async_add_entities([LastEventSensor(entry)])


class LastEventSensor(GrandstreamEntity, SensorEntity):
    """Store the most recently received webhook event."""

    _attr_translation_key = "last_event"
    _attr_icon = "mdi:bell-ring"
    _attr_should_poll = False

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_last_event"
        self._attr_native_value = None
        self._attr_extra_state_attributes = {}

    async def async_added_to_hass(self) -> None:
        """Subscribe to incoming webhook data."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_EVENT.format(entry_id=self._entry.entry_id), self._handle_event
            )
        )

    def _handle_event(self, payload: dict) -> None:
        self._attr_native_value = (
            payload.get("event") or payload.get("type") or payload.get("Event") or "received"
        )
        self._attr_extra_state_attributes = {"payload": payload}
        self.async_write_ha_state()

