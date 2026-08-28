"""Camera platform for Grandstream GDS37xx."""

import asyncio
from urllib.parse import quote

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME

from . import GrandstreamConfigEntry
from .api import GrandstreamError
from .const import CONF_RTSP_PASSWORD, CONF_RTSP_PORT
from .entity import GrandstreamEntity


async def async_setup_entry(hass, entry, async_add_entities):
    """Expose all three documented GDS RTSP streams."""
    snapshots = GrandstreamSnapshotProvider(entry)
    async_add_entities(
        [
            GrandstreamCamera(entry, snapshots, 0, "camera_high"),
            GrandstreamCamera(entry, snapshots, 4, "camera_medium"),
            GrandstreamCamera(entry, snapshots, 8, "camera_low"),
        ]
    )


class GrandstreamSnapshotProvider:
    """Serialize GDS JPEG authentication and share one fresh preview."""

    def __init__(self, entry: GrandstreamConfigEntry) -> None:
        self._entry = entry
        self._lock = asyncio.Lock()
        self._image: bytes | None = None
        self._fetched_at = 0.0

    async def async_image(self) -> bytes | None:
        """Return a snapshot cached briefly for concurrent camera entities."""
        loop = asyncio.get_running_loop()
        async with self._lock:
            if self._image is not None and loop.time() - self._fetched_at < 30:
                return self._image
            try:
                image = await self._entry.runtime_data.snapshot()
            except GrandstreamError:
                if self._image is not None:
                    return self._image
                raise
            self._image = image
            self._fetched_at = loop.time()
            return self._image


class GrandstreamCamera(GrandstreamEntity, Camera):
    """RTSP camera with JPEG snapshots."""

    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(
        self,
        entry: GrandstreamConfigEntry,
        snapshots: GrandstreamSnapshotProvider,
        stream: int,
        translation_key: str,
    ) -> None:
        GrandstreamEntity.__init__(self, entry)
        Camera.__init__(self)
        self._stream = stream
        self._snapshots = snapshots
        self._attr_translation_key = translation_key
        self._attr_unique_id = f"{entry.entry_id}_camera_stream_{stream}"

    async def stream_source(self) -> str:
        """Return the documented RTSP stream URL."""
        data = self._entry.data
        user = quote(data[CONF_USERNAME], safe="")
        password = quote(data.get(CONF_RTSP_PASSWORD) or data[CONF_PASSWORD], safe="")
        return (
            f"rtsp://{user}:{password}@{data[CONF_HOST]}:"
            f"{data[CONF_RTSP_PORT]}/{self._stream}"
        )

    async def async_camera_image(self, width=None, height=None) -> bytes | None:
        """Return a JPEG snapshot."""
        return await self._snapshots.async_image()
