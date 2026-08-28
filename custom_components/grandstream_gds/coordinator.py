"""Shared polling coordinator for Grandstream GDS live status."""

import logging

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import GrandstreamError, SystemStatus
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class GrandstreamStatusCoordinator(DataUpdateCoordinator[SystemStatus]):
    """Fetch all GDS live states with one request."""

    def __init__(self, hass, entry) -> None:
        super().__init__(
            hass,
            logger=_LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}_status",
            # The GDS invalidates the administrator's Web UI session when a
            # second client authenticates. Read once at startup; event states
            # use webhooks and non-event diagnostics will move to SNMP.
            update_interval=None,
        )
        self.entry = entry

    async def _async_update_data(self) -> SystemStatus:
        try:
            return await self.entry.runtime_data.get_system_status()
        except GrandstreamError as err:
            raise UpdateFailed(str(err)) from err
