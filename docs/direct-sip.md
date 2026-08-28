# Direct SIP bridge design

## Goal

Provide a GDS intercom inside Home Assistant without Asterisk, FreePBX, or another PBX.
The bridge is deliberately limited to one GDS call and does not implement extensions,
trunks, voicemail, dial plans, or SIP account management.

## Media architecture

```text
GDS37xx -- SIP/SDP + RTP audio --> lightweight local bridge
GDS37xx -- RTSP video ----------> Home Assistant camera
browser -- WebRTC audio --------> lightweight local bridge
browser -- HA camera -----------> RTSP video
```

Only bidirectional audio is bridged. Video continues to use the camera entity that is already
working, avoiding unnecessary SIP video transcoding.

## Network and TLS boundary

Browser signalling and call controls use Home Assistant's authenticated HTTP/WebSocket
server. In production the browser therefore connects with `wss://` through the same Home
Assistant HTTPS endpoint or reverse proxy (including NGINX) as the rest of the frontend.
The integration must not expose a separate public WebSocket or HTTP server. This also keeps
Home Assistant authentication, certificates, trusted-proxy handling, and CSRF/origin policy
at the single existing entry point.

SIP signalling and RTP audio remain UDP services on the trusted local network because they
are exchanged directly with the GDS. They are not exposed through the reverse proxy. Browser
microphone access requires the Home Assistant frontend to be served in a secure HTTPS context.

## Call lifecycle

1. A GDS webhook reports the doorbell/call event.
2. Home Assistant creates one call session and notifies all selected clients.
3. The first client to answer becomes the media owner.
4. Other clients stop ringing and cannot take over the active call.
5. Hang-up from either side closes SIP, RTP, WebRTC, and the Home Assistant session.
6. Door opening remains an independent authenticated GDS API action.

Outgoing calls use the documented GDS HTTP SIP command through
`grandstream_gds.start_call`; `grandstream_gds.hangup_call` ends the call.

## Prototype acceptance criteria

- Receive and send a direct SIP call without SIP registration or a PBX.
- Negotiate G.711 PCMU/PCMA audio first; add other codecs only if needed.
- Full-duplex audio between one browser and the GDS on the local network.
- Deterministic ownership when several browser clients ring.
- No GDS password, SIP material, or WebRTC credential exposed to the browser.
- Clean timeout and teardown when a browser disappears or the GDS hangs up.
