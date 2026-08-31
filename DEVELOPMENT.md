# Development status

This file tracks real-device validation, remaining tests and planned work. It is intentionally
separate from the user-facing README and should be updated with each functional iteration.

## Validated environment

- Grandstream GDS3710 firmware 1.0.13.9.
- Home Assistant behind HTTPS/WSS and an NGINX reverse proxy.
- Firefox Desktop and Firefox Android.

## Validated on a real GDS3710

### Setup, devices and events

- Configuration flow, challenge/response authentication and automatic HTTPS/HTTP detection.
- Door, remote-PIN and RTSP discovery, including manual PIN fallback when firmware masks values.
- Door 1 and optional Door 2 opening from entities and the intercom card.
- All three RTSP streams, JPEG previews and stable camera display during door actions.
- HTTP event webhook, Last event sensor and physical doorbell event reception.
- Authenticated event snapshot storage in Home Assistant Media.
- Internal temperature, alarm/door status entities and normal GDS Web-session timeout behavior.
- SIP registration persistence across a Home Assistant restart.

### Direct SIP and audio

- UDP `OPTIONS`, authenticated and unauthenticated `REGISTER`, `INVITE`, `ACK`, normal `CANCEL`,
  `BYE`, reject, answer and hang-up flows.
- Registration succeeds with correct Digest credentials and fails with an incorrect username or
  password.
- Incoming and outgoing calls, `100 Trying`, `180 Ringing`, SDP negotiation and RTP reception.
- Bidirectional PCMU audio between browser and GDS without an external PBX.
- Microphone/listening controls, microphone release, both hang-up directions and immediate redial.
- Recovery from previous SIP 486 busy-state regressions.
- Physical calls expose `from_number`, `called_number`, `request_uri`, `to` and source address.
- Called-number filters, the broadcast destination and rejection of unsupported destinations.
- Multi-account matching using active SIP Server IP/FQDN and SIP User ID, with manual override.

### Card, popup and browser behavior

- Optional camera and door controls, configurable icons, labels and text visibility.
- Native entity pickers and the four-tab visual editor: General, Calls, Buttons and Advanced.
- First-answer ownership across PC and phone; a non-owning popup closes after five seconds.
- Global popup without a dashboard card, including audio, controls and restart recovery.
- Automatic dashboard discovery and navigation without first opening the destination view.
- Navigation strips Lovelace edit parameters and falls back to the popup when the card stays hidden.
- Automatic Lovelace resource registration without duplicate module loading.
- Firefox Desktop background-tab ringtone and renewed microphone permission.
- Firefox Android first-call ringtone and full-duplex audio over reverse-proxied HTTPS/WSS.
- Backgrounding a mobile call releases the client and triggers the 15-second disconnect grace.

## Implemented, awaiting more real-device testing

- Version 1.0.1 compatibility for the trailing comma serialized by the GDS in its doorbell target.
- Frontend version 54 camera initialization in a completely fresh browser context.
- Automatic doorbell destination discovery and population when the GDS field is empty.
- Live-camera recovery after network interruption and extended use.
- Malformed or uncommon SIP `CANCEL`/`BYE` transaction sequences.
- Snapshot classification using real door-opening, call, motion and alarm payload examples.
- Final mapping of real user/card, alarm, tamper and motion event payload variants.
- SNMP temperature and health discovery on additional firmware variants.
- NTP, time-zone and daylight-saving configuration on the physical device.
- Bonjour/mDNS discovery on additional network configurations.
- Rejection when a known destination has no eligible connected browser.
- Additional SIP multi-account combinations, including FQDN/IP equivalence and ambiguity.
- Physical expiry of restored SIP registration leases after an extended offline period.

## Release validation

### Remaining V1 smoke test

- Perform one clean HACS install or upgrade against the reviewed release.

### Production regression checklist

- Call the GDS broadcast destination stored as `1003,` and confirm Ringing becomes active.
- Confirm all eligible clients receive the broadcast and first-answer ownership works.
- Confirm bidirectional audio and clean hang-up.
- Confirm camera rendering in a fresh browser after frontend version 54.
- Export diagnostics and confirm SIP credentials are redacted.

## Roadmap

### V2 architecture: vendor-neutral intercom core

- Separate the Home Assistant entities, Lovelace frontend, call routing, SIP/RTP engine and browser
  WebSocket media bridge from vendor-specific device control.
- Define a hardware-adapter interface for authentication, capability discovery, doors, cameras,
  snapshots, notification programming, status and diagnostics.
- Keep GDS371x and GDS372x as separate Grandstream adapters and allow future adapters for other
  SIP/RTSP intercom manufacturers without duplicating the Home Assistant or frontend layers.
- Treat this as a V2 refactor rather than a 1.x requirement so stable GDS3710 behavior remains the
  priority during the current release cycle.

### Call policies and routing

- Separate a genuinely unknown number from a known destination with no connected eligible client.
- Add a configurable grace period, initially around five seconds, before rejecting a valid call with
  no connected client so Home Assistant automations can react.
- Add a configurable maximum ringing duration for valid calls, including an option to defer to the
  GDS timeout.
- Expose the last called number and rejection reason more directly for automations.
- Add a runtime-selectable unknown-destination policy: immediate reject, ring then reject, or leave
  ringing until timeout.
- Optionally answer and play announcements such as “number not valid” or “nobody is available”
  before hanging up; a SIP error response alone cannot carry audio.
- Add many-to-many routing between dialled numbers, Home Assistant users and client terminals.
- Allow two registered Home Assistant clients to call each other.
- Define precedence when users have several clients or shared tablets serve several users.

### Configuration and protocol hardening

- Validate the GDS3712 as the second member of the shared GDS371x firmware family. Core HTTP, SIP,
  RTSP, snapshot, notification and both-relay paths are expected to be reusable; keypad/RFID
  features are model-dependent.
- Add GDS3725/GDS3726/GDS3727 through a family-specific adapter after collecting the endpoints and
  non-secret configuration mappings listed in `docs/GDS372X_COMPATIBILITY.md`. Reuse the shared SIP,
  webhook, entity and frontend layers, but do not assume the GDS371x login, P-values, snapshot URL
  or `/0`, `/4`, `/8` RTSP paths.
- Replace broad SNMP discovery with targeted reads from the official Grandstream GDS MIB when SNMP
  is enabled. Use `systemTemperature` (`1.3.6.1.4.1.42397.1.3.2.7.0`) to refresh temperature
  periodically without opening a Web session, while retaining the initial HTTP value if SNMP is
  unavailable.
- Read `versionBoot`, `versionCore`, `versionBase` and `versionProg` through SNMP at a slower cadence
  and confirm on the physical GDS which value corresponds to the user-visible firmware version
  before replacing the HTTP-derived firmware value. Keep the remaining version components in
  diagnostics or attributes.
- Keep transient doorbell, door, alarm and call events driven exclusively by HTTP notifications and
  direct SIP. SNMP polling and the limited periodic trap are not reliable backups for short-lived
  events and must not introduce competing state sources.
- Configure all required GDS settings from Home Assistant while previewing changes and preserving
  unrelated settings.
- Generate or accept a SIP secret and configure it on both HA and the selected GDS account.
- Complete SIP UDP retransmission rules, dialog routing, malformed-call recovery and clearer errors.
- Improve RTP buffering, packet-loss and jitter handling; complete PCMA receive and transmit support.
- Evaluate WebRTC only if broader testing shows a material advantage over the authenticated
  Home Assistant WebSocket bridge.
- Add broader Home Assistant integration, packaging and release tests.
