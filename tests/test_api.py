"""Tests for the dependency-free parts of the GDS client."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest

if "aiohttp" not in sys.modules:
    aiohttp = ModuleType("aiohttp")
    aiohttp.ClientError = type("ClientError", (Exception,), {})
    aiohttp.ClientResponse = type("ClientResponse", (), {})
    aiohttp.ClientSession = type("ClientSession", (), {})
    sys.modules["aiohttp"] = aiohttp

_SPEC = importlib.util.spec_from_file_location(
    "grandstream_api",
    Path(__file__).parents[1] / "custom_components" / "grandstream_gds" / "api.py",
)
assert _SPEC and _SPEC.loader
_API = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_API)


class ChallengeHashTests(unittest.TestCase):
    """Verify the documented challenge formulas."""

    def test_admin_challenge_hash(self) -> None:
        self.assertEqual(
            _API.challenge_hash("challenge", _API.ADMIN_SALT, "secret"),
            "b4a3c5049ca21345c0f18d6b2156f2f5",
        )

    def test_door_challenge_hash_uses_remote_pin(self) -> None:
        self.assertEqual(
            _API.challenge_hash("challenge", "1234", "secret"),
            "24b49f64dd5fb2cf14a069d8f2be9130",
        )

    def test_jpeg_challenge_differs_from_admin(self) -> None:
        self.assertNotEqual(
            _API.challenge_hash("challenge", _API.JPEG_SALT, "secret"),
            _API.challenge_hash("challenge", _API.ADMIN_SALT, "secret"),
        )

    def test_door_pins_produce_distinct_responses(self) -> None:
        self.assertNotEqual(
            _API.challenge_hash("challenge", "1111", "secret"),
            _API.challenge_hash("challenge", "2222", "secret"),
        )


if __name__ == "__main__":
    unittest.main()
