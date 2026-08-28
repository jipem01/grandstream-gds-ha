"""Event sensor for Grandstream GDS37xx."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature

from . import GrandstreamConfigEntry
from .const import DATA_COORDINATORS, DATA_EVENT_CALLBACKS, DATA_SIP_SERVERS, DOMAIN
from .entity import GrandstreamCoordinatorEntity, GrandstreamEntity
from .event import event_details, is_call_event, is_door_open_event


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up GDS event sensors."""
    entities = [
            LastEventSensor(entry),
            LastDoorOpeningSensor(entry),
            LastDoorUserSensor(entry),
            LastCallSensor(entry),
        ]
    coordinator = hass.data[DOMAIN][DATA_COORDINATORS][entry.entry_id]
    if coordinator.data.temperature is not None:
        entities.append(TemperatureSensor(entry, coordinator))
    if coordinator.data.uptime is not None:
        entities.append(StatusTextSensor(entry, coordinator, "uptime", "uptime", "mdi:timer-outline"))
    if coordinator.data.firmware is not None:
        entities.append(StatusTextSensor(entry, coordinator, "firmware", "firmware", "mdi:chip"))
    if hass.data.get(DOMAIN, {}).get(DATA_SIP_SERVERS, {}).get(entry.entry_id):
        entities.append(SipRegisteredDevicesSensor(entry))
    async_add_entities(entities)


class SipRegisteredDevicesSensor(GrandstreamEntity, SensorEntity):
    """Expose the direct SIP registrar table without polling."""

    _attr_translation_key = "sip_registered_devices"
    _attr_icon = "mdi:account-network"
    _attr_should_poll = False

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_sip_registered_devices"
        self._attr_native_value = 0
        self._attr_extra_state_attributes = {"devices": []}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        _transport, protocol = self.hass.data[DOMAIN][DATA_SIP_SERVERS][
            self._entry.entry_id
        ]
        self.async_on_remove(protocol.add_registration_callback(self._update))

    def _update(self, registrations: list[dict]) -> None:
        self._attr_native_value = len(registrations)
        self._attr_extra_state_attributes = {"devices": registrations}
        self.async_write_ha_state()


class TemperatureSensor(GrandstreamCoordinatorEntity, SensorEntity):
    """GDS internal system temperature."""

    _attr_translation_key = "temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry, coordinator) -> None:
        super().__init__(entry, coordinator)
        self._attr_unique_id = f"{entry.entry_id}_temperature"

    @property
    def native_value(self):
        return self.coordinator.data.temperature


class StatusTextSensor(GrandstreamCoordinatorEntity, SensorEntity):
    """Text diagnostic supplied by sysinfo."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, entry, coordinator, key, translation_key, icon) -> None:
        super().__init__(entry, coordinator)
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = translation_key
        self._attr_icon = icon

    @property
    def native_value(self):
        return getattr(self.coordinator.data, self._key)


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
        await super().async_added_to_hass()
        callbacks = self.hass.data.setdefault(DOMAIN, {}).setdefault(
            DATA_EVENT_CALLBACKS, {}
        )
        entry_callbacks = callbacks.setdefault(self._entry.entry_id, set())
        entry_callbacks.add(self._handle_event)

        def remove_callback() -> None:
            entry_callbacks.discard(self._handle_event)
            if not entry_callbacks:
                callbacks.pop(self._entry.entry_id, None)

        self.async_on_remove(remove_callback)

    def _handle_event(self, payload: dict) -> None:
        """Update the sensor from an event belonging to this config entry."""
        self._attr_native_value = (
            payload.get("event") or payload.get("type") or payload.get("Event") or "received"
        )
        self._attr_extra_state_attributes = {"payload": payload}
        self.async_write_ha_state()


class FilteredEventSensor(LastEventSensor):
    """Base class for a sensor updated by selected GDS events."""

    def accepts(self, payload: dict) -> bool:
        """Return whether this event should update the sensor."""
        return True

    def value(self, details: dict[str, str | None]) -> str:
        """Return the state value for an accepted event."""
        return details["event_type"] or "received"

    def _handle_event(self, payload: dict) -> None:
        """Update from a matching event."""
        if not self.accepts(payload):
            return
        details = event_details(payload)
        self._attr_native_value = self.value(details)[:255]
        self._attr_extra_state_attributes = {
            key: value for key, value in details.items() if value
        }
        self.async_write_ha_state()


class LastDoorOpeningSensor(FilteredEventSensor):
    """Store the most recent successful door-opening event."""

    _attr_translation_key = "last_door_opening"
    _attr_icon = "mdi:door-open"

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_last_door_opening"

    def accepts(self, payload: dict) -> bool:
        return is_door_open_event(payload)


class LastDoorUserSensor(LastDoorOpeningSensor):
    """Store the user or card from the most recent door opening."""

    _attr_translation_key = "last_door_user"
    _attr_icon = "mdi:account-key"

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_last_door_user"

    def value(self, details: dict[str, str | None]) -> str:
        return details["username"] or details["card_id"] or "unknown"


class LastCallSensor(FilteredEventSensor):
    """Store the most recent call event."""

    _attr_translation_key = "last_call"
    _attr_icon = "mdi:phone-log"

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        super().__init__(entry)
        self._attr_unique_id = f"{entry.entry_id}_last_call"

    def accepts(self, payload: dict) -> bool:
        return is_call_event(payload)

    def value(self, details: dict[str, str | None]) -> str:
        return (
            details["called_number"]
            or details["sip_number"]
            or details["from_number"]
            or details["event_type"]
            or "call"
        )
