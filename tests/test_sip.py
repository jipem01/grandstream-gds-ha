"""Tests for the dependency-free direct SIP endpoint."""

import importlib.util
import hashlib
from pathlib import Path
import sys
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "grandstream_sip",
    Path(__file__).parents[1] / "custom_components" / "grandstream_gds" / "sip.py",
)
assert _SPEC and _SPEC.loader
_SIP = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _SIP
_SPEC.loader.exec_module(_SIP)


INVITE = b"""INVITE sip:ha@192.168.1.10 SIP/2.0\r
Via: SIP/2.0/UDP 192.168.1.20:5060;branch=z9hG4bK-test\r
From: <sip:gds@192.168.1.20>;tag=gds1\r
To: <sip:ha@192.168.1.10>\r
Call-ID: call-123\r
CSeq: 1 INVITE\r
Content-Type: application/sdp\r
Content-Length: 5\r
\r
v=0\r
"""

REGISTER = b"""REGISTER sip:192.168.1.10 SIP/2.0\r
Via: SIP/2.0/UDP 192.168.1.20:5060;branch=z9hG4bK-register\r
From: <sip:gds@192.168.1.10>;tag=gds1\r
To: <sip:gds@192.168.1.10>\r
Call-ID: register-123\r
CSeq: 1 REGISTER\r
Contact: <sip:gds@192.168.1.20:5060>\r
Expires: 3600\r
Content-Length: 0\r
\r
"""


class FakeTransport:
    def __init__(self):
        self.packets = []

    def sendto(self, packet, address=None):
        self.packets.append((packet, address))

    def get_extra_info(self, name):
        return ("0.0.0.0", 5060) if name == "sockname" else None


class SipTests(unittest.TestCase):
    def test_parse_and_response(self):
        request = _SIP.SipRequest.parse(INVITE)
        self.assertEqual(request.method, "INVITE")
        self.assertEqual(request.headers["call-id"], "call-123")
        response = _SIP.sip_response(request, 180, "Ringing", to_tag="ha1")
        self.assertIn(b"SIP/2.0 180 Ringing", response)
        self.assertIn(b"Call-ID: call-123", response)
        self.assertIn(b"tag=ha1", response)
        self.assertEqual(
            _SIP.sip_uri_user('"Interphone" <sip:1000@192.168.1.10>;tag=1'),
            "1000",
        )

    def test_g711_sdp_offer_and_answer(self):
        request = _SIP.SipRequest.parse(INVITE)
        offer = _SIP.parse_sdp_audio(
            request.body
            + "c=IN IP4 192.168.1.20\r\n"
            + "m=audio 4000 RTP/AVP 111 8 0\r\n"
            + "a=rtpmap:8 PCMA/8000\r\n",
            "192.168.1.20",
        )
        self.assertEqual(offer.port, 4000)
        self.assertEqual(offer.payload_type, 8)
        self.assertEqual(offer.codec, "PCMA")
        answer = _SIP.build_sdp_answer("192.168.1.10", 20000, offer)
        self.assertIn("m=audio 20000 RTP/AVP 8", answer)
        self.assertIn("a=rtpmap:8 PCMA/8000", answer)

    def test_mulaw_encoder_known_silence(self):
        self.assertEqual(_SIP._linear_to_mulaw(0), 0xFF)

    def test_rtp_audio_bridge_payloads(self):
        received = []
        protocol = _SIP.RtpAudioProtocol()
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.advertised_remote_address = ("192.168.1.20", 4000)
        protocol.add_audio_callback(received.append)
        packet = bytes.fromhex("80000001000000aabbccddee") + b"\xff" * 160
        protocol.datagram_received(packet, ("192.168.1.20", 5008))
        self.assertEqual(received, [b"\xff" * 160])
        self.assertEqual(protocol.remote_address, ("192.168.1.20", 5008))
        protocol.send_audio_payload(0, b"\xfe" * 160)
        self.assertEqual(len(transport.packets[0][0]), 172)
        self.assertEqual(protocol.packets_sent, 1)

    def test_invite_rings_then_can_be_rejected(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details))
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        self.assertIn(b"100 Trying", transport.packets[0][0])
        self.assertIn(b"180 Ringing", transport.packets[1][0])
        self.assertEqual(transitions[0][0], "ringing")
        self.assertEqual(transitions[0][1]["from_number"], "gds")
        self.assertEqual(transitions[0][1]["called_number"], "ha")
        self.assertTrue(protocol.reject())
        self.assertIn(b"486 Busy Here", transport.packets[2][0])
        self.assertEqual(transitions[-1][0], "ended")

    def test_second_call_gets_busy(self):
        protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        other = INVITE.replace(b"call-123", b"call-456")
        protocol.datagram_received(other, ("192.168.1.21", 5060))
        self.assertIn(b"486 Busy Here", transport.packets[-1][0])

    def test_broadcast_and_missing_destination_policy(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details)),
            broadcast_number="1004",
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        self.assertTrue(transitions[-1][1]["broadcast"] is False)
        protocol.hangup()

        broadcast = INVITE.replace(b"sip:ha@192.168.1.10", b"sip:1004@192.168.1.10")
        protocol.datagram_received(broadcast, ("192.168.1.20", 5060))
        self.assertIn(b"180 Ringing", transport.packets[-1][0])
        self.assertEqual(transitions[-1][1]["called_number"], "1004")
        self.assertTrue(transitions[-1][1]["broadcast"])
        protocol.hangup()

        distinct_user = INVITE.replace(
            b"sip:ha@192.168.1.10", b"sip:1004,@192.168.1.10"
        )
        protocol.datagram_received(distinct_user, ("192.168.1.20", 5060))
        self.assertIn(b"180 Ringing", transport.packets[-1][0])
        self.assertEqual(transitions[-1][1]["called_number"], "1004")
        self.assertTrue(transitions[-1][1]["broadcast"])
        protocol.hangup()

        generic_user = INVITE.replace(
            b"sip:ha@192.168.1.10", b"sip:frontdesk,@192.168.1.10"
        )
        protocol.datagram_received(generic_user, ("192.168.1.20", 5060))
        self.assertEqual(transitions[-1][1]["called_number"], "frontdesk,")
        self.assertFalse(transitions[-1][1]["broadcast"])

        missing = INVITE.replace(
            b"INVITE sip:ha@192.168.1.10", b"INVITE sip:192.168.1.10"
        )
        protocol.datagram_received(missing, ("192.168.1.20", 5060))
        self.assertIn(b"484 Address Incomplete", transport.packets[-1][0])
        self.assertEqual(transitions[-1][1]["reason"], "missing_called_number")

    def test_unknown_destination_is_rejected_before_ringing(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details)),
            destination_callback=lambda called, broadcast: broadcast or called == "1004",
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        unknown = INVITE.replace(b"sip:ha@192.168.1.10", b"sip:3333@192.168.1.10")
        protocol.datagram_received(unknown, ("192.168.1.20", 5060))
        self.assertIn(b"SIP/2.0 404 Not Found", transport.packets[-1][0])
        self.assertEqual(transitions[-1][1]["reason"], "unsupported_called_number")
        self.assertFalse(protocol.diagnostics()["active_call"])

    def test_local_hangup_clears_dialog(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details))
        )
        protocol.connection_made(FakeTransport())
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        self.assertTrue(protocol.hangup())
        self.assertFalse(protocol.diagnostics()["active_call"])
        self.assertEqual(transitions[-1], ("ended", {"reason": "local_hangup"}))
        self.assertFalse(protocol.hangup())

    def test_answered_incoming_call_sends_bye_on_hangup(self):
        protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        protocol.answered = True
        self.assertTrue(protocol.hangup())
        self.assertIn(b"BYE sip:gds@192.168.1.20 SIP/2.0", transport.packets[-1][0])
        self.assertIn(b"CSeq: 2 BYE", transport.packets[-1][0])

    def test_options_updates_safe_diagnostics(self):
        protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
        transport = FakeTransport()
        protocol.connection_made(transport)
        options = INVITE.replace(b"INVITE sip:", b"OPTIONS sip:").replace(
            b"CSeq: 1 INVITE", b"CSeq: 1 OPTIONS"
        )
        protocol.datagram_received(options, ("192.168.1.30", 5090))
        diagnostics = protocol.diagnostics()
        self.assertTrue(diagnostics["listening"])
        self.assertEqual(diagnostics["local_address"], ("0.0.0.0", 5060))
        self.assertEqual(diagnostics["packets_received"], 1)
        self.assertEqual(diagnostics["packets_sent"], 1)
        self.assertEqual(diagnostics["last_method"], "OPTIONS")
        self.assertEqual(diagnostics["last_remote_address"], "192.168.1.30")
        self.assertIn(b"SIP/2.0 200 OK", transport.packets[0][0])

    def test_malformed_packet_is_counted(self):
        protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
        protocol.connection_made(FakeTransport())
        protocol.datagram_received(b"not-sip", ("192.168.1.30", 5090))
        diagnostics = protocol.diagnostics()
        self.assertEqual(diagnostics["packets_received"], 1)
        self.assertEqual(diagnostics["parse_errors"], 1)
        self.assertIsNone(diagnostics["last_method"])

    def test_register_is_accepted(self):
        async def run_test():
            updates = []
            protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
            transport = FakeTransport()
            protocol.connection_made(transport)
            protocol.add_registration_callback(updates.append)
            protocol.datagram_received(REGISTER, ("192.168.1.20", 5060))
            response = transport.packets[0][0]
            self.assertIn(b"SIP/2.0 200 OK", response)
            self.assertIn(b"Contact: <sip:gds@192.168.1.20:5060>", response)
            self.assertIn(b"Expires: 3600", response)
            self.assertEqual(protocol.diagnostics()["packets_sent"], 1)
            self.assertEqual(len(protocol.registrations()), 1)
            self.assertEqual(updates[-1][0]["address"], "192.168.1.20")
            self.assertEqual(
                protocol.diagnostics()["last_registration"]["action"], "stored"
            )

            unregister = REGISTER.replace(b"Expires: 3600", b"Expires: 0")
            protocol.datagram_received(unregister, ("192.168.1.20", 5060))
            self.assertEqual(protocol.registrations(), [])
            self.assertEqual(updates[-1], [])
            self.assertEqual(
                protocol.diagnostics()["last_registration"]["action"], "removed"
            )
            protocol.connection_lost(None)

        import asyncio
        asyncio.run(run_test())

    def test_register_digest_authentication(self):
        async def run_test():
            protocol = _SIP.DirectSipProtocol(
                lambda _phase, _details: None,
                auth_username="gds",
                auth_password="secret",
            )
            transport = FakeTransport()
            protocol.connection_made(transport)

            protocol.datagram_received(REGISTER, ("192.168.1.20", 5060))
            challenge = transport.packets[-1][0]
            self.assertIn(b"SIP/2.0 401 Unauthorized", challenge)
            self.assertIn(b"WWW-Authenticate: Digest", challenge)
            self.assertEqual(protocol.registrations(), [])

            uri = "sip:192.168.1.10"
            realm = protocol.auth_realm
            nonce = protocol.auth_nonce
            nc = "00000001"
            cnonce = "client-nonce"
            md5 = lambda value: hashlib.md5(value.encode()).hexdigest()
            ha1 = md5(f"gds:{realm}:secret")
            ha2 = md5(f"REGISTER:{uri}")
            response = md5(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
            authorization = (
                f'Authorization: Digest username="gds", realm="{realm}", '
                f'nonce="{nonce}", uri="{uri}", response="{response}", '
                f'qop=auth, nc={nc}, cnonce="{cnonce}"\r\n'
            ).encode()
            authenticated = REGISTER.replace(
                b"Content-Length: 0\r\n", authorization + b"Content-Length: 0\r\n"
            )
            protocol.datagram_received(authenticated, ("192.168.1.20", 5060))
            self.assertIn(b"SIP/2.0 200 OK", transport.packets[-1][0])
            self.assertEqual(len(protocol.registrations()), 1)
            self.assertNotIn("secret", repr(protocol.diagnostics()))
            protocol.connection_lost(None)

        import asyncio
        asyncio.run(run_test())

    def test_register_digest_rejects_wrong_password(self):
        protocol = _SIP.DirectSipProtocol(
            lambda _phase, _details: None,
            auth_username="gds",
            auth_password="secret",
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        bad = REGISTER.replace(
            b"Content-Length: 0\r\n",
            b'Authorization: Digest username="gds", realm="wrong", nonce="bad", '
            b'uri="sip:192.168.1.10", response="bad"\r\nContent-Length: 0\r\n',
        )
        protocol.datagram_received(bad, ("192.168.1.20", 5060))
        self.assertIn(b"SIP/2.0 401 Unauthorized", transport.packets[-1][0])
        self.assertEqual(protocol.registrations(), [])

    def test_authenticated_listener_rejects_invite_before_registration(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details)),
            auth_username="gds",
            auth_password="secret",
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        self.assertIn(b"SIP/2.0 403 Forbidden", transport.packets[-1][0])
        self.assertEqual(transitions, [])


class OutgoingSipTests(unittest.IsolatedAsyncioTestCase):
    async def test_configured_sip_server_selects_matching_account(self):
        protocol = _SIP.DirectSipProtocol(
            lambda _phase, _details: None,
            configured_accounts=[("192.168.1.10", "gds")],
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(REGISTER, ("192.168.1.20", 5060))
        second = (
            REGISTER.replace(b"sip:gds@", b"sip:gds2@")
            .replace(b"sip:192.168.1.10 SIP/2.0", b"sip:pbx.example.net SIP/2.0")
            .replace(b"register-123", b"register-456")
        )
        protocol.datagram_received(second, ("192.168.1.21", 5060))
        call = __import__("asyncio").create_task(protocol.start_outgoing_call())
        for _ in range(20):
            if b"INVITE " in transport.packets[-1][0]:
                break
            await __import__("asyncio").sleep(0.01)
        self.assertIn(b"INVITE sip:gds@192.168.1.20:5060", transport.packets[-1][0])
        protocol.hangup()
        call.cancel()
        await __import__("asyncio").sleep(0)

    async def test_multiple_accounts_require_or_learn_a_selection(self):
        protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(REGISTER, ("192.168.1.20", 5060))
        second = REGISTER.replace(b"sip:gds@", b"sip:gds2@").replace(
            b"register-123", b"register-456"
        )
        protocol.datagram_received(second, ("192.168.1.21", 5060))
        with self.assertRaisesRegex(ValueError, "Multiple GDS SIP accounts"):
            await protocol.start_outgoing_call()

        protocol.datagram_received(INVITE, ("192.168.1.20", 5060))
        protocol.reject()
        call = __import__("asyncio").create_task(protocol.start_outgoing_call())
        for _ in range(20):
            if len(transport.packets) > 5:
                break
            await __import__("asyncio").sleep(0.01)
        self.assertIn(b"INVITE sip:gds@192.168.1.20:5060", transport.packets[-1][0])
        protocol.hangup()
        call.cancel()
        await __import__("asyncio").sleep(0)

    async def test_registered_contact_can_be_called_directly(self):
        transitions = []
        protocol = _SIP.DirectSipProtocol(
            lambda phase, details: transitions.append((phase, details))
        )
        transport = FakeTransport()
        protocol.connection_made(transport)
        protocol.datagram_received(REGISTER, ("192.168.1.20", 5060))

        call = __import__("asyncio").create_task(protocol.start_outgoing_call("gds"))
        for _ in range(20):
            if len(transport.packets) > 1:
                break
            await __import__("asyncio").sleep(0.01)
        invite = transport.packets[-1][0]
        self.assertIn(b"INVITE sip:gds@192.168.1.20:5060 SIP/2.0", invite)
        request = _SIP.SipRequest.parse(invite)
        response_body = (
            "v=0\r\n"
            "c=IN IP4 192.168.1.20\r\n"
            "m=audio 5008 RTP/AVP 0\r\n"
            "a=rtpmap:0 PCMU/8000\r\n"
        )
        response = (
            "SIP/2.0 200 OK\r\n"
            f"From: {request.headers['from']}\r\n"
            f"To: {request.headers['to']};tag=gds-answer\r\n"
            f"Call-ID: {request.headers['call-id']}\r\n"
            "CSeq: 1 INVITE\r\n"
            "Content-Type: application/sdp\r\n"
            f"Content-Length: {len(response_body.encode())}\r\n\r\n"
            f"{response_body}"
        ).encode()
        protocol.datagram_received(response, ("192.168.1.20", 5060))
        self.assertTrue(await call)
        self.assertTrue(protocol.answered)
        self.assertEqual(protocol.audio_offer.codec, "PCMU")
        self.assertEqual(transitions[-1][0], "calling")
        self.assertIn(b"ACK sip:gds@192.168.1.20:5060 SIP/2.0", transport.packets[-1][0])
        self.assertIn(b"Via: SIP/2.0/UDP 192.168.1.10;", transport.packets[-1][0])
        self.assertEqual(
            protocol.diagnostics()["rtp"]["remote_address"],
            ("192.168.1.20", 5008),
        )
        self.assertEqual(
            protocol.diagnostics()["rtp"]["advertised_remote_address"],
            ("192.168.1.20", 5008),
        )
        self.assertTrue(protocol.hangup())
        await __import__("asyncio").sleep(0)
        self.assertIn(b"BYE sip:gds@192.168.1.20:5060 SIP/2.0", transport.packets[-1][0])
        protocol.connection_lost(None)

    def test_unexpired_registration_can_be_restored(self):
        import asyncio
        from datetime import datetime, timedelta, timezone

        async def run_test():
            protocol = _SIP.DirectSipProtocol(lambda _phase, _details: None)
            protocol.connection_made(FakeTransport())
            protocol.restore_registrations(
                [
                    {
                        "contact": "<sip:gds@192.168.1.20:5060>",
                        "address": "192.168.1.20",
                        "port": 5060,
                        "expires_at": (
                            datetime.now(timezone.utc) + timedelta(minutes=5)
                        ).isoformat(),
                    },
                    {
                        "contact": "<sip:old@192.168.1.21:5060>",
                        "address": "192.168.1.21",
                        "port": 5060,
                        "expires_at": (
                            datetime.now(timezone.utc) - timedelta(minutes=5)
                        ).isoformat(),
                    },
                ]
            )
            self.assertEqual(len(protocol.registrations()), 1)
            self.assertEqual(protocol.registrations()[0]["address"], "192.168.1.20")
            protocol.connection_lost(None)

        asyncio.run(run_test())


if __name__ == "__main__":
    unittest.main()
