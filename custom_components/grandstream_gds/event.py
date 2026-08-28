"""Helpers for normalizing Grandstream event notification payloads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _normalized(payload: Mapping[str, Any]) -> dict[str, str]:
    return {
        str(key).lower().replace("_", "").replace("-", ""): str(value).strip()
        for key, value in payload.items()
        if value is not None and str(value).strip()
    }


def _first(values: Mapping[str, str], *keys: str) -> str | None:
    return next((values[key] for key in keys if values.get(key)), None)


def event_details(payload: Mapping[str, Any]) -> dict[str, str | None]:
    """Extract stable fields from different GDS firmware/template variants."""
    values = _normalized(payload)
    return {
        "event_type": _first(values, "event", "type", "eventtype"),
        "message": _first(values, "message", "content", "warningmsg", "eventmessage"),
        "date": _first(values, "date", "datetime", "time", "timestamp"),
        "username": _first(values, "username", "user", "name"),
        "card_id": _first(values, "cardid", "cardnumber", "card"),
        "sip_number": _first(values, "sipnum", "sipnumber", "phonenumber", "number"),
        "from_number": _first(values, "fromnumber", "callernumber"),
        "called_number": _first(values, "callednumber", "destinationnumber"),
        "door": _first(values, "doornum", "doornumber", "door"),
        "mac": _first(values, "mac", "macaddress"),
    }


def _search_text(payload: Mapping[str, Any]) -> str:
    details = event_details(payload)
    return " ".join(
        value.casefold()
        for key in ("event_type", "message")
        if (value := details[key])
    )


def is_door_open_event(payload: Mapping[str, Any]) -> bool:
    """Return whether the payload describes a successful door opening."""
    text = _search_text(payload)
    successful = any(
        phrase in text
        for phrase in ("open door", "door open", "door opened", "unlock door")
    )
    rejected = any(
        phrase in text
        for phrase in ("unauthorized", "attempt", "abnormal", "invalid", "failed")
    )
    return successful and not rejected


def is_call_event(payload: Mapping[str, Any]) -> bool:
    """Return whether the payload describes a SIP/phone call."""
    text = _search_text(payload)
    return any(
        phrase in text
        for phrase in ("phone call", "sip call", "call log", "incoming call", "call ended")
    )


def call_phase(payload: Mapping[str, Any]) -> str | None:
    """Return ringing, calling, ended, or None from a GDS event."""
    text = _search_text(payload)
    if any(
        phrase in text
        for phrase in (
            "hangup", "hang up", "onhook", "on hook", "call ended", "call end",
            "call finished", "missed call", "no answer", "busy", "call rejected",
            "call cancelled", "call canceled",
        )
    ):
        return "ended"
    if any(
        phrase in text
        for phrase in ("answered", "connected", "offhook", "off hook", "talking")
    ):
        return "calling"
    if any(
        phrase in text
        for phrase in (
            "phone call", "incoming call", "doorbell", "door bell", "ringing"
        )
    ):
        return "ringing"
    if any(phrase in text for phrase in ("sip call", "outgoing call", "call started")):
        return "calling"
    return None


def event_categories(payload: Mapping[str, Any]) -> set[str]:
    """Return snapshot categories matching a GDS event."""
    text = _search_text(payload)
    categories: set[str] = set()
    if is_door_open_event(payload):
        categories.add("door_opening")
    if is_call_event(payload):
        categories.add("call")
        # On the GDS371x, pressing the doorbell is reported as a Phone call.
        if payload.get("source") != "sip" or any(
            phrase in text for phrase in ("doorbell", "door bell", "incoming call", "ringing")
        ):
            categories.add("doorbell")
    if any(phrase in text for phrase in ("doorbell", "door bell", "ring")):
        categories.add("doorbell")
    if "motion" in text:
        categories.add("motion")
    if any(
        phrase in text
        for phrase in ("alarm", "dismantle", "tamper", "abnormal", "hostage")
    ):
        categories.add("alarm")
    return categories
