# GDS372x compatibility research

This document covers the Grandstream GDS3720 product family: GDS3725, GDS3726 and GDS3727.
It separates documented capabilities from endpoints that still require hardware verification.

Primary references:

- [Grandstream GDS3720 Series](https://www.grandstream.com/products/facility-management/facility-access-systems/gds3720-series)
- [GDS372x user manual](https://documentation.grandstream.com/knowledge-base/gds372x-user-manual/)
- [GDS37xx HTTP API](https://www.grandstream.com/hubfs/Product_Documentation/gds37xx_http_api.pdf)
- [GDS372x firmware](https://www.grandstream.com/support/firmware)

## Compatibility assessment

| Integration area | Documentation | Current status |
| --- | --- | --- |
| SIP registration and calls | SIP, UDP, G.711 µ-law/A-law and account registration documented | Existing SIP engine should be reusable; hardware test required |
| Browser audio | PCMU is documented | Expected reusable after SIP validation |
| RTSP | RTSP server, Digest/Basic authentication and two streams documented | Stream URL paths are not stated in the user manual |
| HTTP door opening | Disable, Challenge+Response and Basic modes documented | Common API is referenced; endpoint must be tested on 372x firmware |
| Door relays | Two on GDS3725/3726, one on GDS3727 | Capability profile implemented; control mapping unverified |
| Alarm inputs | Three on GDS3725/3726, two on GDS3727 | New entity layout required |
| Event notifications | Per-event Action URLs documented | Payload format and configuration P-values unverified |
| Snapshots | Event snapshots and local/FTP storage documented | Authenticated on-demand JPEG endpoint unverified |
| HTTP configuration | GDS37xx API referenced by the manual | 372x P-values/configuration template still required |
| SNMP | Not established by the public 372x manual | Do not assume the GDS371x MIB applies |

## Manual configuration for an initial interoperability test

These settings can be prepared from the GDS372x Web UI without assuming undocumented P-values.

### HTTP door control

Under **Access Control Settings → Basic Settings → Open Door Settings**:

1. Set each physical relay to **Open Door** as appropriate for the installation.
2. Enable **HTTP API Remote Open Door**.
3. Select **Challenge+Response Authentication** for the first test.
4. Enable **HTTP API Open Door Compatibility Mode** when the device is accessed through HTTPS.
5. Configure the Door 1 and, where present, Door 2 remote SIP/open-door passwords.

The manual explicitly refers to the common GDS37xx HTTP API, but the exact response and endpoint
must be captured before the integration enables automatic support.

### Direct SIP toward Home Assistant

Under **Account → Basic Settings** for one account:

1. Enable the account.
2. Set the SIP server to the Home Assistant IP address or FQDN.
3. Set the SIP server port to the integration listener port, normally UDP 5060.
4. Select UDP transport for the first interoperability test.
5. Configure the SIP User ID and the same optional Digest username/password as Home Assistant.
6. Prefer PCMU/G.711 µ-law first; PCMA can be enabled after the existing PCMU path is validated.

Under **Access Control Settings → Basic Settings → Doorbell Settings**:

1. Select the configured SIP account as **Doorbell Call Out Account**.
2. Select **Call the Specified Number**.
3. Use **Serial Hunting** for the first test.
4. Add the Home Assistant destination or broadcast extension.
5. Keep the documented 60-second doorbell timeout initially.

The 372x supports up to four indexed schedules and up to fifteen call numbers, rather than the
single comma-serialized field currently used by the GDS371x adapter.

### RTSP and camera

Under **Monitoring → RTSP**:

1. Enable the RTSP server; it is disabled by default.
2. Keep port 554 unless the installation requires another port.
3. Configure a dedicated RTSP username and password.
4. Prefer Digest authentication.
5. Configure Stream 1 as the main 1920×1080 stream and Stream 2 as the lower-bandwidth stream.

The integration must not reuse the GDS371x `/0`, `/4` and `/8` paths until the two 372x paths have
been observed from the Web UI, ONVIF discovery or a packet capture.

### Event notification

Under **Maintenance → Event Notification**, the 372x exposes separate Action URLs for:

- boot, registration, login and logout;
- relay trigger/off, valid and invalid card, digital input trigger/off;
- incoming, outgoing, missed, established and terminated calls.

For a first test, point each relevant Action URL at the integration webhook and add a fixed query
parameter identifying the event when the Web UI permits it. The precise HTTP method, substitutions,
payload and configuration parameters must be captured before automatic programming is implemented.

## Adapter design

The existing `GrandstreamGDSClient` remains the validated GDS371x implementation. GDS372x support
should be introduced behind a family adapter selected after a conservative model probe:

1. common transport and endpoint probing;
2. family-specific authentication and configuration parameter mapping;
3. capability-driven doors, alarm inputs and camera stream creation;
4. shared SIP, webhook normalization, Home Assistant entities and frontend;
5. explicit unsupported errors when an endpoint has not been verified.

No GDS372x functionality should be advertised as supported solely because its SIP stack or common
API documentation resembles the GDS371x.

## Hardware information required

One diagnostic session with any GDS3725/3726/3727 should collect only non-secret information:

- model and firmware values returned after login;
- authentication response fields and cookie names, with tokens redacted;
- supported `goform/config` module names and non-secret P-value names;
- HTTP open-door challenge response shape;
- ONVIF or RTSP URLs for Stream 1 and Stream 2;
- authenticated JPEG snapshot URL;
- one Event Notification request for each relevant category;
- SIP `REGISTER` and `INVITE` structure without credentials.

Secrets, PINs, authentication hashes, session cookies and webhook tokens must never be attached to
issues or stored in fixtures.

