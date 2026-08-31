"""Tests for documented GDS model profiles."""

import importlib.util
from pathlib import Path
import sys
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "grandstream_models",
    Path(__file__).parents[1] / "custom_components" / "grandstream_gds" / "models.py",
)
assert _SPEC and _SPEC.loader
_MODELS = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODELS
_SPEC.loader.exec_module(_MODELS)


class ModelProfileTests(unittest.TestCase):
    """Keep model detection conservative and capability-driven."""

    def test_validated_gds3710(self) -> None:
        profile = _MODELS.profile_for_model("GDS3710")
        self.assertEqual(profile.family, _MODELS.GDSFamily.GDS371X)
        self.assertTrue(profile.validated)
        self.assertEqual(profile.video_streams, 3)

    def test_gds3712_shares_family_but_is_not_claimed_validated(self) -> None:
        profile = _MODELS.profile_for_model("GDS-3712")
        self.assertEqual(profile.family, _MODELS.GDSFamily.GDS371X)
        self.assertFalse(profile.validated)
        self.assertTrue(profile.configuration_api_verified)

    def test_gds372x_hardware_capabilities(self) -> None:
        profile = _MODELS.profile_for_model("gds 3727")
        self.assertEqual(profile.family, _MODELS.GDSFamily.GDS372X)
        self.assertEqual(profile.video_streams, 2)
        self.assertEqual(profile.maximum_doors, 1)
        self.assertEqual(profile.alarm_inputs, 2)
        self.assertFalse(profile.configuration_api_verified)

    def test_unknown_model_is_not_assumed_compatible(self) -> None:
        profile = _MODELS.profile_for_model("GDS3799")
        self.assertEqual(profile.family, _MODELS.GDSFamily.UNKNOWN)
        self.assertIsNone(profile.video_streams)
        self.assertFalse(profile.http_api_documented)
