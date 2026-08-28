"""Live binary sensors for Grandstream GDS37xx."""

from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.event import async_call_later

from .const import DATA_COORDINATORS, DATA_EVENT_CALLBACKS, DOMAIN
from .entity import GrandstreamCoordinatorEntity, GrandstreamEntity
from .event import call_phase

CALL_STATE_TIMEOUT = 120


@dataclass(frozen=True, slots=True)
class StatusBinaryDescription:
    key: str
    translation_key: str
    device_class: BinarySensorDeviceClass | None = None
    icon: str | None = None


DESCRIPTIONS = (
    StatusBinaryDescription("tamper", "tamper", BinarySensorDeviceClass.TAMPER),
    StatusBinaryDescription("door_1", "door_1_status", BinarySensorDeviceClass.DOOR),
    StatusBinaryDescription("door_2", "door_2_status", BinarySensorDeviceClass.DOOR),
    StatusBinaryDescription("alarm_input_1", "alarm_input_1", None, "mdi:electric-switch"),
    StatusBinaryDescription("alarm_input_2", "alarm_input_2", None, "mdi:electric-switch"),
    StatusBinaryDescription("alarm_output", "alarm_output", None, "mdi:alarm-light"),
    StatusBinaryDescription("sip_registered", "sip_registered", BinarySensorDeviceClass.CONNECTIVITY),
)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][DATA_COORDINATORS][entry.entry_id]
    entities = [
        StatusBinarySensor(entry, coordinator, description)
        for description in DESCRIPTIONS
        if getattr(coordinator.data, description.key) is not None
    ]
    entities.extend((CallStateSensor(entry, "calling"), CallStateSensor(entry, "ringing")))
    async_add_entities(entities)


class StatusBinarySensor(GrandstreamCoordinatorEntity, BinarySensorEntity):
    """A binary value supplied by the shared sysinfo request."""

    def __init__(self, entry, coordinator, description: StatusBinaryDescription) -> None:
        super().__init__(entry, coordinator)
        self.status_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_translation_key = description.translation_key
        self._attr_device_class = description.device_class
        self._attr_icon = description.icon

    @property
    def is_on(self) -> bool | None:
        return getattr(self.coordinator.data, self.status_description.key)


class CallStateSensor(GrandstreamEntity, BinarySensorEntity):
    """One state of the direct SIP call lifecycle."""

    _attr_should_poll = False

    def __init__(self, entry, state: str) -> None:
        super().__init__(entry)
        self._state = state
        self._attr_unique_id = f"{entry.entry_id}_{state}"
        self._attr_translation_key = state
        self._attr_icon = "mdi:phone-in-talk" if state == "calling" else "mdi:phone-ring"
        self._attr_is_on = False
        self._cancel_timeout = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        callbacks = self.hass.data.setdefault(DOMAIN, {}).setdefault(
            DATA_EVENT_CALLBACKS, {}
        )
        entry_callbacks = callbacks.setdefault(self._entry.entry_id, set())
        entry_callbacks.add(self._handle_event)

        def remove_callback() -> None:
            entry_callbacks.discard(self._handle_event)
            if self._cancel_timeout is not None:
                self._cancel_timeout()

        self.async_on_remove(remove_callback)

    def _handle_event(self, payload: dict) -> None:
        phase = call_phase(payload)
        if phase is None:
            return
        if self._cancel_timeout is not None:
            self._cancel_timeout()
            self._cancel_timeout = None
        self._attr_is_on = phase == self._state
        self._attr_extra_state_attributes = {
            key: payload[key]
            for key in (
                "called_number",
                "from_number",
                "remote_address",
                "call_id",
                "source",
                "broadcast",
            )
            if payload.get(key) is not None
        }
        if phase in ("ringing", "calling"):
            self._cancel_timeout = async_call_later(
                self.hass, CALL_STATE_TIMEOUT, self._async_timeout
            )
        self.async_write_ha_state()

    async def _async_timeout(self, _now) -> None:
        self._cancel_timeout = None
        self._attr_is_on = False
        self.async_write_ha_state()
