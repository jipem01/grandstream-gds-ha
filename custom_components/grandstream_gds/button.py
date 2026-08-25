"""Door control for Grandstream GDS37xx."""

from homeassistant.components.button import ButtonEntity

from . import GrandstreamConfigEntry
from .const import CONF_ENABLE_DOOR_2, CONF_REMOTE_PIN, CONF_REMOTE_PIN_2
from .entity import GrandstreamEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the available open-door buttons."""
    entities = [OpenDoorButton(entry, 1, CONF_REMOTE_PIN)]
    if entry.data.get(CONF_ENABLE_DOOR_2, False):
        entities.append(OpenDoorButton(entry, 2, CONF_REMOTE_PIN_2))
    async_add_entities(entities)


class OpenDoorButton(GrandstreamEntity, ButtonEntity):
    """Open door 1."""

    _attr_icon = "mdi:door-open"

    def __init__(
        self, entry: GrandstreamConfigEntry, door: int, pin_key: str
    ) -> None:
        super().__init__(entry)
        self._door = door
        self._pin_key = pin_key
        self._attr_translation_key = f"open_door_{door}"
        self._attr_unique_id = f"{entry.entry_id}_open_door_{door}"

    async def async_press(self) -> None:
        """Open this door using its configured remote PIN."""
        await self._entry.runtime_data.open_door(self._entry.data[self._pin_key])
