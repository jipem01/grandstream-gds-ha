"""Shared Grandstream GDS entity."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import GrandstreamConfigEntry
from .const import DOMAIN


class GrandstreamEntity(Entity):
    """Base entity for one GDS config entry."""

    _attr_has_entity_name = True

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        self._entry = entry
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Grandstream",
            model="GDS37xx",
            name=entry.title,
            configuration_url=entry.runtime_data.base_url,
        )


class GrandstreamCoordinatorEntity(CoordinatorEntity):
    """Base entity backed by the shared GDS status coordinator."""

    _attr_has_entity_name = True

    def __init__(self, entry: GrandstreamConfigEntry, coordinator) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="Grandstream",
            model=coordinator.data.model or "GDS37xx",
            name=entry.title,
            configuration_url=entry.runtime_data.base_url,
            sw_version=coordinator.data.firmware,
        )
