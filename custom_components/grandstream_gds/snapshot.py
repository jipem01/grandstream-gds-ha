"""Event-triggered snapshot storage for Grandstream GDS37xx."""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SNAPSHOT_ALARM,
    CONF_SNAPSHOT_CALL,
    CONF_SNAPSHOT_DOORBELL,
    CONF_SNAPSHOT_DOOR_OPENING,
    CONF_SNAPSHOT_MOTION,
    EVENT_SNAPSHOT_SAVED,
)
from .event import event_categories, event_details

_LOGGER = logging.getLogger(__name__)

CATEGORY_OPTIONS = {
    "doorbell": CONF_SNAPSHOT_DOORBELL,
    "door_opening": CONF_SNAPSHOT_DOOR_OPENING,
    "call": CONF_SNAPSHOT_CALL,
    "motion": CONF_SNAPSHOT_MOTION,
    "alarm": CONF_SNAPSHOT_ALARM,
}


def _safe_name(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_") or "gds"


def snapshot_enabled(entry, payload: dict[str, Any]) -> bool:
    """Return whether any enabled snapshot category matches the event."""
    return any(
        entry.options.get(CATEGORY_OPTIONS[category], False)
        for category in event_categories(payload)
    )


async def async_capture_event_snapshot(
    hass: HomeAssistant, entry, payload: dict[str, Any]
) -> None:
    """Capture an authenticated JPEG and save it in Home Assistant Media."""
    if not snapshot_enabled(entry, payload):
        return

    media_root = hass.config.media_dirs.get("local")
    if media_root is None:
        _LOGGER.warning("No local Home Assistant media directory is configured")
        return

    try:
        image = await entry.runtime_data.snapshot()
    except Exception:  # Home Assistant logs the device-specific failure details.
        _LOGGER.exception("Unable to capture event snapshot from %s", entry.title)
        return

    now: datetime = dt_util.now()
    details = event_details(payload)
    category = next(iter(event_categories(payload)), "event")
    relative = Path(
        "grandstream_gds",
        _safe_name(entry.title),
        now.strftime("%Y-%m-%d"),
        f"{now.strftime('%H-%M-%S-%f')}_{_safe_name(category)}.jpg",
    )
    destination = Path(media_root) / relative

    def write_snapshot() -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(image)

    await hass.async_add_executor_job(write_snapshot)
    media_content_id = "media-source://media_source/local/" + relative.as_posix()
    hass.bus.async_fire(
        EVENT_SNAPSHOT_SAVED,
        {
            "config_entry_id": entry.entry_id,
            "media_content_id": media_content_id,
            "category": category,
            "event_type": details["event_type"],
        },
    )
