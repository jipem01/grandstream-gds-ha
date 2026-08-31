"""Small direct SIP user agent for one Grandstream GDS call."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
import secrets
import socket
from typing import Any


@dataclass(frozen=True, slots=True)
class SipRequest:
    """Parsed SIP request needed by the single-call endpoint."""

    method: str
    uri: str
    version: str
    headers: dict[str, str]
    body: str

    @classmethod
    def parse(cls, packet: bytes) -> "SipRequest":
        text = packet.decode("utf-8", errors="replace")
        head, _, body = text.partition("\r\n\r\n")
        lines = head.split("\r\n")
        method, uri, version = lines[0].split(" ", 2)
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            headers[name.strip().casefold()] = value.strip()
        return cls(method.upper(), uri, version, headers, body)


@dataclass(frozen=True, slots=True)
class SdpAudioOffer:
    """Audio transport selected from a SIP SDP offer."""

    address: str
    port: int
    payload_type: int
    codec: str


def parse_sdp_audio(body: str, fallback_address: str) -> SdpAudioOffer:
    """Select G.711 PCMU or PCMA from an SDP offer."""
    address = fallback_address
    audio_port: int | None = None
    payloads: list[int] = []
    codecs: dict[int, str] = {0: "PCMU", 8: "PCMA"}
    in_audio = False
    for raw_line in body.replace("\r", "").split("\n"):
        line = raw_line.strip()
        if line.startswith("c=IN IP4 "):
            address = line.removeprefix("c=IN IP4 ").split()[0]
        elif line.startswith("m="):
            fields = line[2:].split()
            in_audio = len(fields) >= 4 and fields[0] == "audio"
            if in_audio:
                audio_port = int(fields[1])
                payloads = [int(value) for value in fields[3:] if value.isdigit()]
        elif in_audio and line.casefold().startswith("a=rtpmap:"):
            mapping = line.split(":", 1)[1].split(None, 1)
            if len(mapping) == 2 and mapping[0].isdigit():
                codecs[int(mapping[0])] = mapping[1].split("/", 1)[0].upper()
    if not audio_port:
        raise ValueError("The SIP invitation has no usable audio media port")
    for payload in payloads:
        codec = codecs.get(payload)
        if codec in ("PCMU", "PCMA"):
            return SdpAudioOffer(address, audio_port, payload, codec)
    raise ValueError("The SIP invitation does not offer G.711 PCMU or PCMA")


def build_sdp_answer(address: str, port: int, offer: SdpAudioOffer) -> str:
    """Build a send/receive G.711 SDP answer."""
    session_id = int(datetime.now(timezone.utc).timestamp())
    return "\r\n".join(
        (
            "v=0",
            f"o=homeassistant {session_id} {session_id} IN IP4 {address}",
            "s=Grandstream GDS call",
            f"c=IN IP4 {address}",
            "t=0 0",
            f"m=audio {port} RTP/AVP {offer.payload_type}",
            f"a=rtpmap:{offer.payload_type} {offer.codec}/8000",
            "a=sendrecv",
            "",
        )
    )


def build_sdp_offer(address: str, port: int) -> str:
    """Build a PCMU/PCMA offer for an outgoing intercom call."""
    session_id = int(datetime.now(timezone.utc).timestamp())
    return "\r\n".join(
        (
            "v=0",
            f"o=homeassistant {session_id} {session_id} IN IP4 {address}",
            "s=Home Assistant intercom call",
            f"c=IN IP4 {address}",
            "t=0 0",
            f"m=audio {port} RTP/AVP 0 8",
            "a=rtpmap:0 PCMU/8000",
            "a=rtpmap:8 PCMA/8000",
            "a=sendrecv",
            "",
        )
    )


def sip_uri_user(value: str | None) -> str | None:
    """Extract the user/number from a SIP URI or name-address header."""
    if not value:
        return None
    match = re.search(r"sips?:([^@;>]+)", value, re.IGNORECASE)
    if not match or "@" not in value[match.start():]:
        return None
    return match.group(1)


def sip_dial_number(value: str | None) -> str | None:
    """Normalize a GDS numeric extension while preserving generic SIP users.

    The GDS serializes its comma-separated doorbell target list with a trailing
    comma even when it contains a single extension. Some firmware also carries
    that delimiter into the Request-URI user. A comma remains significant for
    every non-numeric, generic SIP user.
    """
    normalized = (value or "").strip()
    numeric_list_item = re.fullmatch(r"([0-9]+),", normalized)
    if numeric_list_item:
        normalized = numeric_list_item.group(1)
    return normalized or None


def sip_uri_host(value: str | None) -> str | None:
    """Extract a normalized host from a SIP server value or URI."""
    if not value:
        return None
    candidate = re.sub(r"^sips?:", "", value.strip(), flags=re.IGNORECASE)
    candidate = candidate.split(";", 1)[0].split("/", 1)[0]
    if "@" in candidate:
        candidate = candidate.rsplit("@", 1)[1]
    if candidate.startswith("["):
        return candidate[1:].split("]", 1)[0].casefold()
    return candidate.split(":", 1)[0].rstrip(".").casefold() or None


async def sip_hosts_match(left: str | None, right: str | None) -> bool:
    """Compare SIP hosts literally, then by their resolved IP addresses."""
    left_host, right_host = sip_uri_host(left), sip_uri_host(right)
    if not left_host or not right_host:
        return False
    if left_host == right_host:
        return True
    loop = asyncio.get_running_loop()
    try:
        left_info, right_info = await asyncio.gather(
            loop.getaddrinfo(left_host, None, type=socket.SOCK_DGRAM),
            loop.getaddrinfo(right_host, None, type=socket.SOCK_DGRAM),
        )
    except OSError:
        return False
    return bool(
        {item[4][0] for item in left_info} & {item[4][0] for item in right_info}
    )


class RtpAudioProtocol(asyncio.DatagramProtocol):
    """Observe the negotiated RTP stream before browser audio is attached."""

    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.packets_received = 0
        self.bytes_received = 0
        self.last_received: str | None = None
        self.last_payload_type: int | None = None
        self.last_sequence: int | None = None
        self.packets_sent = 0
        self.bytes_sent = 0
        self._send_sequence = secrets.randbelow(65536)
        self._send_timestamp = secrets.randbelow(2**32)
        self._ssrc = secrets.randbelow(2**32)
        self._audio_callbacks: set[Callable[[bytes], None]] = set()
        self.remote_address: tuple[str, int] | None = None
        self.advertised_remote_address: tuple[str, int] | None = None
        self.last_source_address: tuple[str, int] | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self.packets_received += 1
        self.bytes_received += len(data)
        self.last_received = datetime.now(timezone.utc).isoformat()
        if addr:
            self.last_source_address = (str(addr[0]), int(addr[1]))
            # Grandstream devices may advertise one RTP port in SDP while actually
            # sourcing media from another. This is needed for our unconnected outbound
            # RTP socket only; incoming calls already use a connected UDP transport.
            if self.advertised_remote_address is not None:
                self.remote_address = self.last_source_address
        if len(data) >= 4 and data[0] >> 6 == 2:
            self.last_payload_type = data[1] & 0x7F
            self.last_sequence = int.from_bytes(data[2:4], "big")
            header_length = 12 + 4 * (data[0] & 0x0F)
            if len(data) >= header_length:
                payload = data[header_length:]
                for callback in tuple(self._audio_callbacks):
                    callback(payload)

    def add_audio_callback(self, callback: Callable[[bytes], None]) -> Callable[[], None]:
        """Subscribe to raw G.711 payloads."""
        self._audio_callbacks.add(callback)
        return lambda: self._audio_callbacks.discard(callback)

    def send_audio_payload(self, payload_type: int, payload: bytes) -> None:
        """Wrap one encoded audio block in RTP and send it to the GDS."""
        if self.transport is None:
            raise ValueError("RTP transport is not active")
        header = bytes((0x80, payload_type & 0x7F)) + self._send_sequence.to_bytes(
            2, "big"
        ) + self._send_timestamp.to_bytes(4, "big") + self._ssrc.to_bytes(4, "big")
        packet = header + payload
        self.transport.sendto(packet, self.remote_address)
        self.packets_sent += 1
        self.bytes_sent += len(packet)
        self._send_sequence = (self._send_sequence + 1) & 0xFFFF
        self._send_timestamp = (self._send_timestamp + len(payload)) & 0xFFFFFFFF

    def diagnostics(self) -> dict[str, Any]:
        local_address = None
        remote_address = self.remote_address
        if self.transport:
            local_address = self.transport.get_extra_info("sockname")
            remote_address = remote_address or self.transport.get_extra_info("peername")
        return {
            "listening": self.transport is not None,
            "local_address": local_address,
            "remote_address": remote_address,
            "advertised_remote_address": self.advertised_remote_address,
            "last_source_address": self.last_source_address,
            "packets_received": self.packets_received,
            "bytes_received": self.bytes_received,
            "last_received": self.last_received,
            "last_payload_type": self.last_payload_type,
            "last_sequence": self.last_sequence,
            "packets_sent": self.packets_sent,
            "bytes_sent": self.bytes_sent,
        }

    async def send_test_tone(
        self, payload_type: int, *, duration: float = 2.0, frequency: float = 440.0
    ) -> None:
        """Send a short G.711 tone using 20 ms RTP packets."""
        if self.transport is None:
            raise ValueError("RTP transport is not active")
        if payload_type != 0:
            raise ValueError("The RTP test tone currently requires PCMU payload type 0")
        sample_rate = 8000
        samples_per_packet = 160
        packet_count = max(1, round(duration * sample_rate / samples_per_packet))
        phase = 0
        for _ in range(packet_count):
            payload = bytearray()
            for offset in range(samples_per_packet):
                sample = round(9000 * math.sin(2 * math.pi * frequency * (phase + offset) / sample_rate))
                payload.append(_linear_to_mulaw(sample))
            self.send_audio_payload(payload_type, bytes(payload))
            phase += samples_per_packet
            await asyncio.sleep(0.02)


def _linear_to_mulaw(sample: int) -> int:
    """Encode a signed 16-bit PCM sample as ITU-T G.711 mu-law."""
    bias = 0x84
    clip = 32635
    sign = 0x80 if sample < 0 else 0
    magnitude = min(abs(sample), clip) + bias
    exponent = max(0, min(7, magnitude.bit_length() - 8))
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def sip_response(
    request: SipRequest,
    status: int,
    reason: str,
    *,
    to_tag: str,
    body: str = "",
    extra_headers: tuple[str, ...] = (),
) -> bytes:
    """Build a transaction response preserving the mandatory SIP headers."""
    to_value = request.headers.get("to", "")
    if "tag=" not in to_value.casefold():
        to_value = f"{to_value};tag={to_tag}"
    headers = [
        f"SIP/2.0 {status} {reason}",
        f"Via: {request.headers.get('via', '')}",
        f"From: {request.headers.get('from', '')}",
        f"To: {to_value}",
        f"Call-ID: {request.headers.get('call-id', '')}",
        f"CSeq: {request.headers.get('cseq', '')}",
        "Server: Home Assistant Grandstream GDS",
    ]
    headers.extend(extra_headers)
    if body:
        headers.append("Content-Type: application/sdp")
    headers.append(f"Content-Length: {len(body.encode())}")
    return ("\r\n".join(headers) + "\r\n\r\n" + body).encode()


class DirectSipProtocol(asyncio.DatagramProtocol):
    """Minimal one-dialog SIP endpoint; media is attached in the next layer."""

    def __init__(
        self,
        state_callback: Callable[[str, dict], None],
        hangup_callback: Callable[[], Awaitable[None]] | None = None,
        broadcast_number: str | None = None,
        auth_username: str | None = None,
        auth_password: str | None = None,
        destination_callback: Callable[[str | None, bool], bool] | None = None,
        configured_accounts: list[tuple[str, str]] | None = None,
    ) -> None:
        self.state_callback = state_callback
        self.hangup_callback = hangup_callback
        self.broadcast_number = sip_dial_number(broadcast_number)
        self.auth_username = auth_username or None
        self.auth_password = auth_password or None
        self.auth_realm = "Home Assistant Grandstream GDS"
        self.auth_nonce = secrets.token_hex(16)
        self.destination_callback = destination_callback
        self.configured_accounts = configured_accounts or []
        self.transport: asyncio.DatagramTransport | None = None
        self.invite: SipRequest | None = None
        self.peer: tuple[str, int] | None = None
        self.to_tag = secrets.token_hex(6)
        self.packets_received = 0
        self.packets_sent = 0
        self.parse_errors = 0
        self.last_method: str | None = None
        self.last_remote_address: str | None = None
        self.last_received: str | None = None
        self.last_error: str | None = None
        self._registrations: dict[str, dict[str, Any]] = {}
        self._registration_timers: dict[str, asyncio.TimerHandle] = {}
        self._registration_callbacks: set[Callable[[list[dict[str, Any]]], None]] = set()
        self.last_registration: dict[str, Any] | None = None
        self.preferred_contact_user: str | None = None
        self.audio_offer: SdpAudioOffer | None = None
        self.rtp_transport: asyncio.DatagramTransport | None = None
        self.rtp_protocol: RtpAudioProtocol | None = None
        self.answered = False
        self._media_clients = 0
        self._media_timeout: asyncio.TimerHandle | None = None
        self.outgoing_call_id: str | None = None
        self.outgoing_target_uri: str | None = None
        self.outgoing_peer: tuple[str, int] | None = None
        self.outgoing_from: str | None = None
        self.outgoing_to: str | None = None
        self.outgoing_local_host: str | None = None
        self._outgoing_result: asyncio.Future[bool] | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def connection_lost(self, exc: Exception | None) -> None:
        """Record closure of the UDP listener."""
        self.transport = None
        if exc is not None:
            self.last_error = type(exc).__name__
        for timer in self._registration_timers.values():
            timer.cancel()
        self._registration_timers.clear()
        if self.rtp_transport:
            self.rtp_transport.close()
        self.rtp_transport = None
        self.rtp_protocol = None
        if self._media_timeout:
            self._media_timeout.cancel()
        self._media_timeout = None

    def error_received(self, exc: Exception) -> None:
        """Record a socket error without retaining sensitive packet data."""
        self.last_error = type(exc).__name__

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.packets_received += 1
        self.last_remote_address = addr[0]
        self.last_received = datetime.now(timezone.utc).isoformat()
        try:
            request = SipRequest.parse(data)
        except (ValueError, IndexError):
            self.parse_errors += 1
            self.last_method = None
            return
        self.last_method = request.method
        if request.method == "SIP/2.0":
            self._outgoing_response(request, addr)
            return
        if request.method == "INVITE":
            if self.auth_username and self.auth_password and not any(
                registration["address"] == addr[0]
                for registration in self._registrations.values()
            ):
                self._send(request, addr, 403, "Forbidden")
                return
            self._invite(request, addr)
        elif request.method == "CANCEL":
            self._send(request, addr, 200, "OK")
            if self.invite and self.peer:
                self._send(self.invite, self.peer, 487, "Request Terminated")
            self._end("cancelled")
        elif request.method == "BYE":
            self._send(request, addr, 200, "OK")
            self._end("hangup")
        elif request.method == "OPTIONS":
            self._send(request, addr, 200, "OK")
        elif request.method == "REGISTER":
            self._register(request, addr)
        elif request.method == "ACK" and self.answered:
            self.state_callback(
                "calling",
                {
                    "remote_address": addr[0],
                    "source": "sip",
                    "codec": self.audio_offer.codec if self.audio_offer else None,
                },
            )

    def _register(self, request: SipRequest, addr: tuple[str, int]) -> None:
        """Register a GDS, optionally after SIP Digest authentication."""
        if self.auth_username and self.auth_password and not self._digest_valid(request):
            self.auth_nonce = secrets.token_hex(16)
            self._send(
                request,
                addr,
                401,
                "Unauthorized",
                extra_headers=(
                    f'WWW-Authenticate: Digest realm="{self.auth_realm}", '
                    f'nonce="{self.auth_nonce}", algorithm=MD5, qop="auth"',
                ),
            )
            return
        extra_headers: list[str] = []
        contact = request.headers.get("contact")
        expires = request.headers.get("expires")
        if contact:
            extra_headers.append(f"Contact: {contact}")
        if expires:
            extra_headers.append(f"Expires: {expires}")
        self._send(
            request,
            addr,
            200,
            "OK",
            extra_headers=tuple(extra_headers),
        )
        registration_id = self._registration_id(contact, request, addr)
        lifetime = self._registration_lifetime(contact, expires)
        self.last_registration = {
            "contact": contact,
            "address": addr[0],
            "port": addr[1],
            "expires_header": expires,
            "lifetime_seconds": lifetime,
            "action": "removed" if lifetime <= 0 or contact == "*" else "stored",
        }
        previous_timer = self._registration_timers.pop(registration_id, None)
        if previous_timer:
            previous_timer.cancel()
        if lifetime <= 0 or contact == "*":
            if contact == "*":
                for known_id, item in tuple(self._registrations.items()):
                    if item["address"] == addr[0]:
                        self._registrations.pop(known_id, None)
                        timer = self._registration_timers.pop(known_id, None)
                        if timer:
                            timer.cancel()
            else:
                self._registrations.pop(registration_id, None)
        else:
            expires_at = datetime.now(timezone.utc).timestamp() + lifetime
            self._registrations[registration_id] = {
                "contact": contact,
                "address": addr[0],
                "port": addr[1],
                "server_uri": request.uri,
                "expires_at": datetime.fromtimestamp(
                    expires_at, timezone.utc
                ).isoformat(),
            }
            self._registration_timers[registration_id] = (
                asyncio.get_running_loop().call_later(
                    lifetime, self._expire_registration, registration_id
                )
            )
        self._notify_registrations()

    def _digest_valid(self, request: SipRequest) -> bool:
        """Validate an RFC 2617-style SIP Digest Authorization header."""
        header = request.headers.get("authorization", "")
        if not header.casefold().startswith("digest "):
            return False
        values = {
            match.group(1).casefold(): match.group(2) or match.group(3) or ""
            for match in re.finditer(
                r'(\w+)\s*=\s*(?:"([^"]*)"|([^,\s]+))', header[7:]
            )
        }
        required = ("username", "realm", "nonce", "uri", "response")
        if any(not values.get(key) for key in required):
            return False
        if (
            values["username"] != self.auth_username
            or values["realm"] != self.auth_realm
            or values["nonce"] != self.auth_nonce
            or values["uri"] != request.uri
        ):
            return False
        md5 = lambda value: hashlib.md5(value.encode()).hexdigest()  # noqa: S324
        ha1 = md5(f"{self.auth_username}:{self.auth_realm}:{self.auth_password}")
        ha2 = md5(f"{request.method}:{request.uri}")
        qop = values.get("qop")
        if qop:
            if qop.casefold() != "auth" or not values.get("nc") or not values.get("cnonce"):
                return False
            expected = md5(
                f"{ha1}:{self.auth_nonce}:{values['nc']}:{values['cnonce']}:{qop}:{ha2}"
            )
        else:
            expected = md5(f"{ha1}:{self.auth_nonce}:{ha2}")
        return hmac.compare_digest(expected.casefold(), values["response"].casefold())

    @staticmethod
    def _registration_id(
        contact: str | None, request: SipRequest, addr: tuple[str, int]
    ) -> str:
        """Build a stable key that is unchanged by Contact expiry parameters."""
        if contact and contact != "*":
            return contact.split(";", 1)[0].strip()
        return request.headers.get("to") or request.headers.get("from") or addr[0]

    @staticmethod
    def _registration_lifetime(contact: str | None, expires: str | None) -> int:
        """Read the registration lifetime, preferring a Contact parameter."""
        if contact:
            for parameter in contact.split(";")[1:]:
                name, separator, value = parameter.partition("=")
                if separator and name.strip().casefold() == "expires":
                    try:
                        return max(0, int(value.strip()))
                    except ValueError:
                        break
        try:
            return max(0, int(expires)) if expires is not None else 3600
        except ValueError:
            return 3600

    def _expire_registration(self, registration_id: str) -> None:
        self._registration_timers.pop(registration_id, None)
        self._registrations.pop(registration_id, None)
        self._notify_registrations()

    def add_registration_callback(
        self, callback: Callable[[list[dict[str, Any]]], None]
    ) -> Callable[[], None]:
        """Subscribe to registration-table changes and return an unsubscribe callback."""
        self._registration_callbacks.add(callback)
        callback(self.registrations())
        return lambda: self._registration_callbacks.discard(callback)

    def registrations(self) -> list[dict[str, Any]]:
        """Return a snapshot of current registrations."""
        return [dict(item) for item in self._registrations.values()]

    def restore_registrations(self, registrations: list[dict[str, Any]]) -> None:
        """Restore unexpired SIP leases from Home Assistant storage."""
        now = datetime.now(timezone.utc)
        for item in registrations:
            try:
                expires_at = datetime.fromisoformat(item["expires_at"])
                remaining = (expires_at - now).total_seconds()
                contact = item.get("contact")
                address = str(item["address"])
                port = int(item["port"])
            except (KeyError, TypeError, ValueError):
                continue
            if remaining <= 0:
                continue
            registration_id = (
                contact.split(";", 1)[0].strip() if contact else f"{address}:{port}"
            )
            self._registrations[registration_id] = {
                "contact": contact,
                "address": address,
                "port": port,
                "server_uri": item.get("server_uri"),
                "expires_at": expires_at.isoformat(),
            }
            self._registration_timers[registration_id] = (
                asyncio.get_running_loop().call_later(
                    remaining, self._expire_registration, registration_id
                )
            )
        self._notify_registrations()

    def _notify_registrations(self) -> None:
        registrations = self.registrations()
        for callback in tuple(self._registration_callbacks):
            callback(registrations)

    def _invite(self, request: SipRequest, addr: tuple[str, int]) -> None:
        call_id = request.headers.get("call-id")
        called_number = sip_dial_number(sip_uri_user(request.uri))
        from_number = sip_uri_user(request.headers.get("from"))
        if not called_number:
            self._send(request, addr, 484, "Address Incomplete")
            self.state_callback(
                "ended",
                {
                    "reason": "missing_called_number",
                    "remote_address": addr[0],
                    "source": "sip",
                },
            )
            return
        is_broadcast = called_number == self.broadcast_number
        if self.destination_callback and not self.destination_callback(
            called_number, is_broadcast
        ):
            self._send(request, addr, 404, "Not Found")
            self.state_callback(
                "ended",
                {
                    "reason": "unsupported_called_number",
                    "called_number": called_number,
                    "remote_address": addr[0],
                    "source": "sip",
                },
            )
            return
        if self.invite and self.invite.headers.get("call-id") != call_id:
            self._send(request, addr, 486, "Busy Here")
            return
        if from_number and any(
            sip_uri_user(item.get("contact")) == from_number
            for item in self._registrations.values()
        ):
            self.preferred_contact_user = from_number
        self.invite = request
        self.peer = addr
        try:
            self.audio_offer = parse_sdp_audio(request.body, addr[0])
        except ValueError:
            self.audio_offer = None
        self._send(request, addr, 100, "Trying")
        self._send(request, addr, 180, "Ringing")
        self.state_callback(
            "ringing",
            {
                "call_id": call_id,
                "from": request.headers.get("from"),
                "from_number": from_number,
                "to": request.headers.get("to"),
                "request_uri": request.uri,
                "called_number": called_number,
                "broadcast": is_broadcast,
                "remote_address": addr[0],
                "source": "sip",
            },
        )

    async def start_outgoing_call(self, contact_user: str | None = None) -> bool:
        """Call a registered GDS Contact directly and wait for its SIP answer."""
        if self.invite or self.outgoing_call_id:
            raise ValueError("A SIP call is already active")
        registrations = self.registrations()
        if contact_user:
            registrations = [
                item
                for item in registrations
                if sip_uri_user(item.get("contact")) == contact_user
            ]
        elif self.configured_accounts:
            configured_matches = []
            for item in registrations:
                user = sip_uri_user(item.get("contact"))
                for server, configured_user in self.configured_accounts:
                    if user == configured_user and await sip_hosts_match(
                        item.get("server_uri"), server
                    ):
                        configured_matches.append(item)
                        break
            if configured_matches:
                registrations = configured_matches
        if not contact_user and self.preferred_contact_user and len(registrations) > 1:
            preferred = [
                item
                for item in registrations
                if sip_uri_user(item.get("contact")) == self.preferred_contact_user
            ]
            if preferred:
                registrations = preferred
        if not registrations:
            raise ValueError("No matching GDS SIP account is registered")
        if len(registrations) > 1:
            raise ValueError(
                "Multiple GDS SIP accounts are registered; select the SIP account "
                "in the card's Advanced tab"
            )
        registration = registrations[0]
        contact = registration.get("contact") or ""
        match = re.search(r"<([^>]+)>|(sips?:[^;\s]+)", contact, re.IGNORECASE)
        target_uri = (match.group(1) or match.group(2)) if match else ""
        if not target_uri:
            raise ValueError("The registered GDS Contact is invalid")
        server_uri = registration.get("server_uri") or "sip:homeassistant"
        local_host = re.sub(r"^sips?:", "", server_uri, flags=re.IGNORECASE).split(";", 1)[0]
        local_host = local_host.split(":", 1)[0]
        loop = asyncio.get_running_loop()
        rtp_transport, rtp_protocol = await loop.create_datagram_endpoint(
            RtpAudioProtocol, local_addr=("0.0.0.0", 0)
        )
        local_port = rtp_transport.get_extra_info("sockname")[1]
        call_id = f"{secrets.token_hex(12)}@{local_host}"
        branch = f"z9hG4bK-{secrets.token_hex(8)}"
        from_tag = secrets.token_hex(6)
        from_value = f"<sip:homeassistant@{local_host}>;tag={from_tag}"
        to_value = f"<{target_uri}>"
        body = build_sdp_offer(local_host, local_port)
        packet = "\r\n".join(
            (
                f"INVITE {target_uri} SIP/2.0",
                f"Via: SIP/2.0/UDP {local_host};branch={branch}",
                f"From: {from_value}",
                f"To: {to_value}",
                f"Call-ID: {call_id}",
                "CSeq: 1 INVITE",
                f"Contact: <sip:homeassistant@{local_host}>",
                "Max-Forwards: 70",
                "Content-Type: application/sdp",
                f"Content-Length: {len(body.encode())}",
                "",
                body,
            )
        ).encode()
        self.rtp_transport = rtp_transport
        self.rtp_protocol = rtp_protocol
        self.outgoing_call_id = call_id
        self.outgoing_target_uri = target_uri
        self.outgoing_peer = (str(registration["address"]), int(registration["port"]))
        self.outgoing_from = from_value
        self.outgoing_to = to_value
        self.outgoing_local_host = local_host
        self._outgoing_result = loop.create_future()
        self.transport.sendto(packet, self.outgoing_peer)
        self.packets_sent += 1
        try:
            return await asyncio.wait_for(self._outgoing_result, timeout=15)
        except TimeoutError:
            self._end("outgoing_timeout")
            raise ValueError("The GDS did not answer the SIP call")

    def _outgoing_response(self, response: SipRequest, addr: tuple[str, int]) -> None:
        """Handle a response belonging to the locally initiated INVITE."""
        if not self.outgoing_call_id or response.headers.get("call-id") != self.outgoing_call_id:
            return
        try:
            status = int(response.uri)
        except ValueError:
            return
        if status < 200:
            return
        if status >= 300:
            if self._outgoing_result and not self._outgoing_result.done():
                self._outgoing_result.set_exception(ValueError(f"GDS rejected SIP call ({status})"))
            self._end(f"outgoing_{status}")
            return
        try:
            offer = parse_sdp_audio(response.body, addr[0])
        except ValueError as err:
            if self._outgoing_result and not self._outgoing_result.done():
                self._outgoing_result.set_exception(err)
            self._end("outgoing_invalid_sdp")
            return
        self.audio_offer = offer
        self.rtp_protocol.advertised_remote_address = (offer.address, offer.port)
        self.rtp_protocol.remote_address = self.rtp_protocol.advertised_remote_address
        self.answered = True
        self.outgoing_to = response.headers.get("to", self.outgoing_to or "")
        ack = "\r\n".join(
            (
                f"ACK {self.outgoing_target_uri} SIP/2.0",
                f"Via: SIP/2.0/UDP {self.outgoing_local_host};branch=z9hG4bK-{secrets.token_hex(8)}",
                f"From: {self.outgoing_from}",
                f"To: {self.outgoing_to}",
                f"Call-ID: {self.outgoing_call_id}",
                "CSeq: 1 ACK",
                "Content-Length: 0",
                "",
                "",
            )
        ).encode()
        self.transport.sendto(ack, self.outgoing_peer)
        self.packets_sent += 1
        self.state_callback("calling", {"source": "sip_outgoing", "remote_address": addr[0], "codec": offer.codec})
        if self._outgoing_result and not self._outgoing_result.done():
            self._outgoing_result.set_result(True)

    async def answer(self) -> bool:
        """Answer the current invitation and start its RTP receiver."""
        if not self.invite or not self.peer or self.answered:
            return False
        if self.audio_offer is None:
            raise ValueError("The incoming SIP call has no supported G.711 audio offer")
        loop = asyncio.get_running_loop()
        transport, protocol = await loop.create_datagram_endpoint(
            RtpAudioProtocol,
            local_addr=("0.0.0.0", 0),
            remote_addr=(self.audio_offer.address, self.audio_offer.port),
        )
        local_address, local_port = transport.get_extra_info("sockname")[:2]
        self.rtp_transport = transport
        self.rtp_protocol = protocol
        self.answered = True
        self._send(
            self.invite,
            self.peer,
            200,
            "OK",
            build_sdp_answer(local_address, local_port, self.audio_offer),
            extra_headers=(f"Contact: <sip:homeassistant@{local_address}>",),
        )
        return True

    async def send_test_tone(self, duration: float = 2.0) -> bool:
        """Send an audible tone to the active GDS RTP endpoint."""
        if not self.answered or not self.audio_offer or not self.rtp_protocol:
            return False
        await self.rtp_protocol.send_test_tone(
            self.audio_offer.payload_type, duration=duration
        )
        return True

    def add_media_callback(self, callback: Callable[[bytes], None]) -> Callable[[], None]:
        """Attach one browser media client with a reconnect grace period."""
        if not self.rtp_protocol:
            raise ValueError("RTP transport is not active")
        if self._media_timeout:
            self._media_timeout.cancel()
            self._media_timeout = None
        self._media_clients += 1
        remove_audio = self.rtp_protocol.add_audio_callback(callback)
        removed = False

        def remove() -> None:
            nonlocal removed
            if removed:
                return
            removed = True
            remove_audio()
            self._media_clients = max(0, self._media_clients - 1)
            if self._media_clients == 0 and self.answered:
                self._media_timeout = asyncio.get_running_loop().call_later(
                    15, lambda: asyncio.create_task(self._hangup_after_media_timeout())
                )

        return remove

    async def _hangup_after_media_timeout(self) -> None:
        self._media_timeout = None
        if self._media_clients or not self.answered:
            return
        try:
            if self.hangup_callback:
                await self.hangup_callback()
        finally:
            if self.invite:
                self._end("media_client_timeout")

    def reject(self) -> bool:
        """Reject the current incoming invitation."""
        if not self.invite or not self.peer:
            return False
        self._send(self.invite, self.peer, 486, "Busy Here")
        self._end("rejected")
        return True

    def hangup(self) -> bool:
        """Close the locally tracked dialog and its RTP transport."""
        if self.outgoing_call_id and self.outgoing_peer:
            bye = "\r\n".join(
                (
                    f"BYE {self.outgoing_target_uri} SIP/2.0",
                    f"Via: SIP/2.0/UDP {self.outgoing_local_host};branch=z9hG4bK-{secrets.token_hex(8)}",
                    f"From: {self.outgoing_from}",
                    f"To: {self.outgoing_to}",
                    f"Call-ID: {self.outgoing_call_id}",
                    "CSeq: 2 BYE",
                    "Content-Length: 0",
                    "",
                    "",
                )
            ).encode()
            self.transport.sendto(bye, self.outgoing_peer)
            self.packets_sent += 1
            self._end("local_hangup")
            return True
        if not self.invite:
            return False
        if self.answered and self.peer:
            contact = self.invite.headers.get("contact") or self.invite.headers.get("from", "")
            match = re.search(r"<([^>]+)>|(sips?:[^;\s]+)", contact, re.IGNORECASE)
            target_uri = (match.group(1) or match.group(2)) if match else self.invite.uri
            original_cseq = self.invite.headers.get("cseq", "1 INVITE").split()[0]
            try:
                bye_cseq = int(original_cseq) + 1
            except ValueError:
                bye_cseq = 2
            local_to = self.invite.headers.get("to", "")
            if "tag=" not in local_to.casefold():
                local_to = f"{local_to};tag={self.to_tag}"
            bye = "\r\n".join(
                (
                    f"BYE {target_uri} SIP/2.0",
                    f"Via: SIP/2.0/UDP homeassistant;branch=z9hG4bK-{secrets.token_hex(8)}",
                    f"From: {local_to}",
                    f"To: {self.invite.headers.get('from', '')}",
                    f"Call-ID: {self.invite.headers.get('call-id', '')}",
                    f"CSeq: {bye_cseq} BYE",
                    "Max-Forwards: 70",
                    "Content-Length: 0",
                    "",
                    "",
                )
            ).encode()
            self.transport.sendto(bye, self.peer)
            self.packets_sent += 1
        self._end("local_hangup")
        return True

    def _send(
        self,
        request,
        addr,
        status,
        reason,
        body: str = "",
        extra_headers: tuple[str, ...] = (),
    ) -> None:
        if self.transport:
            self.transport.sendto(
                sip_response(
                    request,
                    status,
                    reason,
                    to_tag=self.to_tag,
                    body=body,
                    extra_headers=extra_headers,
                ),
                addr,
            )
            self.packets_sent += 1

    def diagnostics(self) -> dict[str, Any]:
        """Return non-sensitive listener state for Home Assistant diagnostics."""
        local_address = None
        if self.transport:
            local_address = self.transport.get_extra_info("sockname")
        return {
            "listening": self.transport is not None,
            "local_address": local_address,
            "packets_received": self.packets_received,
            "packets_sent": self.packets_sent,
            "parse_errors": self.parse_errors,
            "last_method": self.last_method,
            "last_remote_address": self.last_remote_address,
            "last_received": self.last_received,
            "last_error": self.last_error,
            "authentication_enabled": bool(
                self.auth_username and self.auth_password
            ),
            "active_call": self.invite is not None or self.outgoing_call_id is not None,
            "answered": self.answered,
            "offered_audio": (
                {
                    "address": self.audio_offer.address,
                    "port": self.audio_offer.port,
                    "payload_type": self.audio_offer.payload_type,
                    "codec": self.audio_offer.codec,
                }
                if self.audio_offer
                else None
            ),
            "rtp": self.rtp_protocol.diagnostics() if self.rtp_protocol else None,
            "media_clients": self._media_clients,
            "registered_devices": self.registrations(),
            "last_registration": self.last_registration,
            "preferred_contact_user": self.preferred_contact_user,
        }

    def _end(self, reason: str) -> None:
        if self.invite or self.outgoing_call_id:
            self.state_callback("ended", {"reason": reason})
        self.invite = None
        self.peer = None
        self.audio_offer = None
        self.answered = False
        self.outgoing_call_id = None
        self.outgoing_target_uri = None
        self.outgoing_peer = None
        self.outgoing_from = None
        self.outgoing_to = None
        self.outgoing_local_host = None
        self._outgoing_result = None
        if self.rtp_transport:
            self.rtp_transport.close()
        self.rtp_transport = None
        self.rtp_protocol = None
        self._media_clients = 0
        if self._media_timeout:
            self._media_timeout.cancel()
        self._media_timeout = None
        self.to_tag = secrets.token_hex(6)
