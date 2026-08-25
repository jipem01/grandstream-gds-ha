"""Camera platform for Grandstream GDS37xx."""

from urllib.parse import quote

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME

from . import GrandstreamConfigEntry
from .const import CONF_RTSP_PORT, CONF_STREAM
from .entity import GrandstreamEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the GDS camera."""
    async_add_entities([GrandstreamCamera(entry)])


class GrandstreamCamera(GrandstreamEntity, Camera):
    """RTSP camera with JPEG snapshots."""

    _attr_translation_key = "camera"
    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        GrandstreamEntity.__init__(self, entry)
        Camera.__init__(self)
        self._attr_unique_id = f"{entry.entry_id}_camera"

    async def stream_source(self) -> str:
        """Return the documented RTSP stream URL."""
        data = self._entry.data
        user = quote(data[CONF_USERNAME], safe="")
        password = quote(data[CONF_PASSWORD], safe="")
        return (
            f"rtsp://{user}:{password}@{data[CONF_HOST]}:"
            f"{data[CONF_RTSP_PORT]}/{data[CONF_STREAM]}"
        )

    async def async_camera_image(self, width=None, height=None) -> bytes | None:
        """Return a JPEG snapshot."""
        return await self._entry.runtime_data.snapshot()

