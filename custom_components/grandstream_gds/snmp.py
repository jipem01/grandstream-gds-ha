"""Safe SNMP discovery for GDS values not supplied by event notifications."""

from __future__ import annotations

import re

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    walk_cmd,
)

SYSTEM_ROOT = "1.3.6.1.2.1.1"
GRANDSTREAM_ROOT = "1.3.6.1.4.1.42397"
SAFE_VALUE = re.compile(
    r"^(?:-?\d+(?:\.\d+)?(?:\s*(?:c|°c|seconds?|minutes?|hours?|days?))?|"
    r"true|false|up|down|online|offline|triggered|untriggered)$",
    re.IGNORECASE,
)


async def async_discover_snmp(
    host: str, community: str, port: int = 161
) -> dict[str, dict[str, str]]:
    """Walk safe system/vendor roots and mask non-diagnostic string values."""
    engine = SnmpEngine()
    target = await UdpTransportTarget.create((host, port), timeout=2, retries=1)
    discovered: dict[str, dict[str, str]] = {}
    try:
        for root in (SYSTEM_ROOT, GRANDSTREAM_ROOT):
            iterator = walk_cmd(
                engine,
                CommunityData(community, mpModel=1),
                target,
                ContextData(),
                ObjectType(ObjectIdentity(root)),
                lexicographicMode=False,
                maxCalls=500,
            )
            async for error, status, _index, var_binds in iterator:
                if error:
                    discovered[f"error:{root}"] = {"error": str(error)}
                    break
                if status:
                    discovered[f"error:{root}"] = {"error": status.prettyPrint()}
                    break
                for oid_value, value in var_binds:
                    oid = oid_value.prettyPrint()
                    raw = value.prettyPrint()
                    discovered[oid] = {
                        "type": type(value).__name__,
                        "value": raw if SAFE_VALUE.fullmatch(raw.strip()) else f"<masked length={len(raw)}>",
                    }
    finally:
        engine.close_dispatcher()
    return discovered
