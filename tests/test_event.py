"""Tests for Grandstream event normalization."""

import importlib.util
from pathlib import Path
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "grandstream_event",
    Path(__file__).parents[1] / "custom_components" / "grandstream_gds" / "event.py",
)
assert _SPEC and _SPEC.loader
_EVENT = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_EVENT)

event_details = _EVENT.event_details
event_categories = _EVENT.event_categories
call_phase = _EVENT.call_phase
is_call_event = _EVENT.is_call_event
is_door_open_event = _EVENT.is_door_open_event


class EventTests(unittest.TestCase):
    def test_enriched_door_event(self):
        payload = {
            "event": "Use card open door",
            "username": "Jerome",
            "card_id": "378690700",
            "door": "1",
        }
        self.assertTrue(is_door_open_event(payload))
        self.assertEqual(event_details(payload)["username"], "Jerome")
        self.assertEqual(event_details(payload)["card_id"], "378690700")

    def test_rejected_opening_is_not_success(self):
        self.assertFalse(
            is_door_open_event({"content": "Unauthorized door opening attempt"})
        )

    def test_phone_call(self):
        payload = {"type": "Phone call", "SIPNUM": "1001"}
        self.assertTrue(is_call_event(payload))
        self.assertEqual(event_details(payload)["sip_number"], "1001")
        self.assertEqual(event_categories(payload), {"call", "doorbell"})
        self.assertEqual(call_phase(payload), "ringing")

    def test_call_lifecycle(self):
        self.assertEqual(call_phase({"event": "SIP call started"}), "calling")
        self.assertEqual(call_phase({"event": "Call answered"}), "calling")
        self.assertEqual(call_phase({"event": "Call ended"}), "ended")
        self.assertEqual(call_phase({"message": "SIP call: no answer"}), "ended")
        self.assertIsNone(call_phase({"event": "Motion Detection"}))

    def test_current_minimal_payload_remains_supported(self):
        payload = {"mac": "00:11:22:33:44:55", "content": "Phone call."}
        self.assertTrue(is_call_event(payload))

    def test_motion_and_alarm_categories(self):
        self.assertEqual(event_categories({"event": "Motion Detection"}), {"motion"})
        self.assertEqual(event_categories({"event": "DI Alarm"}), {"alarm"})


if __name__ == "__main__":
    unittest.main()
