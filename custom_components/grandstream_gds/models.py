"""Known Grandstream GDS model families and documented capabilities."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
import re


class GDSFamily(str, Enum):
    """Protocol families used by Grandstream door stations."""

    GDS371X = "gds371x"
    GDS372X = "gds372x"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class GDSModelProfile:
    """Documented model capabilities, independent from runtime probing."""

    model: str | None
    family: GDSFamily
    validated: bool
    video_streams: int | None
    maximum_doors: int | None
    alarm_inputs: int | None
    http_api_documented: bool
    configuration_api_verified: bool

    def diagnostics(self) -> dict[str, object]:
        """Return a JSON-serializable description for diagnostics."""
        result = asdict(self)
        result["family"] = self.family.value
        return result


_MODEL_CAPABILITIES: dict[str, tuple[GDSFamily, bool, int, int, int, bool]] = {
    # GDS3710 is the physical reference device for the integration. GDS3712
    # shares its official firmware image, but still requires real-device tests.
    "GDS3710": (GDSFamily.GDS371X, True, 3, 2, 2, True),
    "GDS3712": (GDSFamily.GDS371X, False, 3, 2, 2, True),
    # The GDS372x manual documents two video streams and the common GDS37xx
    # HTTP API, but its model-specific configuration P-values and stream URLs
    # have not yet been verified against hardware.
    "GDS3725": (GDSFamily.GDS372X, False, 2, 2, 3, False),
    "GDS3726": (GDSFamily.GDS372X, False, 2, 2, 3, False),
    "GDS3727": (GDSFamily.GDS372X, False, 2, 1, 2, False),
}


def normalize_model(value: str | None) -> str | None:
    """Normalize a model label returned by a device without guessing aliases."""
    normalized = re.sub(r"[^A-Z0-9]", "", (value or "").upper())
    return normalized or None


def profile_for_model(value: str | None) -> GDSModelProfile:
    """Return documented capabilities for a model, or a conservative profile."""
    model = normalize_model(value)
    capabilities = _MODEL_CAPABILITIES.get(model or "")
    if capabilities is None:
        return GDSModelProfile(model, GDSFamily.UNKNOWN, False, None, None, None, False, False)
    family, validated, streams, doors, alarm_inputs, config_verified = capabilities
    return GDSModelProfile(
        model,
        family,
        validated,
        streams,
        doors,
        alarm_inputs,
        True,
        config_verified,
    )
