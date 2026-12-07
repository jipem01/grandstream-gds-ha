[![License](https://img.shields.io/github/license/jipem01/grandstream-gds-ha?color=blue)](LICENSE)
# Grandstream GDS37xx for Home Assistant

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jipem01&repository=grandstream-gds-ha&category=integration)

Local Home Assistant integration for Grandstream GDS37xx door systems. It combines door control,
RTSP cameras, event notifications, status entities and direct browser-to-GDS SIP intercom calls
without requiring Asterisk or another PBX.

## Features

- Setup from the Home Assistant interface.
- Bonjour/mDNS discovery and automatic HTTPS, HTTP, RTSP, door and SIP-account detection.
- Door 1 control and optional Door 2 control with independent remote PINs.
- Three RTSP camera entities with authenticated JPEG previews.
- Local event webhook, detailed Home Assistant events and event-triggered snapshots in Media.
- Door, alarm, tamper, SIP-registration, call-state and internal-temperature entities.
- Optional SNMP monitoring.
- Direct incoming and outgoing calls with bidirectional browser audio and no external PBX.
- Visual Lovelace intercom card with camera, doors, configurable buttons, ringtone and call routing.
- Configurable global incoming-call popup and automatic navigation to an intercom dashboard.
- Actions for GDS event notifications and NTP/time-zone configuration.
- Home Assistant diagnostics for troubleshooting.

## Supported models

- **GDS3710**

Other GDS models are not currently supported.

## Installation

Use the **Open in HACS** button above, or add this repository as a custom HACS integration
repository. Restart Home Assistant, then go to **Settings → Devices & services → Add integration**
and search for **Grandstream GDS37xx**.

The GDS must allow HTTP API remote door opening in **Challenge + Response** mode. Enable Door 2 only
when `ALMOUT1` is configured as **Open Door**, because that output may otherwise control an alarm.

## Event notifications and snapshots

Run `grandstream_gds.configure_event_notifications` with a Home Assistant URL reachable from the
GDS. The optional `default_call_number` is written to the GDS doorbell destination only when that
field is empty; an existing destination is preserved.

For detailed access and call events, configure this **URL Template** on the GDS Event Notification
page:

```json
{"mac":"${MAC}","event":"${TYPE}","message":"${WARNING_MSG}","date":"${DATE}","card_id":"${CARDID}","sip_number":"${SIPNUM}","username":"${USERNAME}","door":"${DOOR_NUM}"}
```

The shorter GDS template is accepted but cannot identify the user, card, SIP number or door. The
webhook URL contains a secret token and must not be published or included in bug reports.

Snapshots can be enabled separately for doorbell presses, door openings, calls, motion and alarms.
Home Assistant retrieves them through the authenticated GDS API and stores them under
**Media → My media → grandstream_gds**. The GDS does not need anonymous LiveView, FTP or email
snapshot delivery.

## Direct SIP

The integration can receive, answer and place calls directly, without Asterisk or another PBX.
Configure the same optional SIP username and password in the integration and selected GDS account.
Use unauthenticated mode only on a trusted network.

Video uses the configured RTSP camera. Microphone access requires HTTPS except in browser-defined
local secure contexts.

## Intercom card

The integration automatically registers its bundled card and incoming-call presenter. No manual
JavaScript resource is required. Add **Grandstream GDS Intercom** through the visual card picker, or
use YAML such as:

```yaml
type: custom:grandstream-gds-intercom
config_entry_id: 01M0YC7BKRYEJ9J0G4K6D1CG62
camera_entity: camera.interphone_portail_camera_flux_2
door_button_entity: button.interphone_portail_ouvrir_la_porte_1
door_button_entity_2: button.interphone_portail_ouvrir_la_porte_2
ringing_entity: binary_sensor.interphone_portail_sonnerie_en_cours
calling_entity: binary_sensor.interphone_portail_appel_en_cours
called_numbers:
  - "1004"
  - "3333"
incoming_presentation: navigate
```

The camera and both door buttons are optional. In simplified mode, selecting the integration fills
the entities automatically. Advanced mode allows explicit entity overrides.

An empty `called_numbers` list accepts every call. A populated list accepts those destinations plus
the integration-wide broadcast number. `incoming_presentation: navigate` moves the current browser
to the view containing the card without retaining Lovelace edit parameters.

For a popup independent of dashboard cards, open **Settings → Devices & services → Grandstream
GDS37xx → Configure → Incoming-call popup**. Its camera, routing, ringtone, controls, labels and
icons are configurable. It can be suppressed when a compatible card is already visible.

## Troubleshooting

- Restart Home Assistant after installing or updating the integration.
- After a frontend update, force-refresh the browser if it still uses an older card version.
- Verify that UDP SIP and the negotiated RTP ports are reachable between HA and the GDS.
- Use HTTPS/WSS when browser microphone permission or audio is unavailable.
- If a call is rejected, inspect `grandstream_gds_event` for `called_number` and `reason`.
- Download integration diagnostics for bug reports; current releases redact credentials and tokens.

## Project information

- [Release notes](CHANGELOG.md)
- [Development status and roadmap](DEVELOPMENT.md)
- [MIT License](LICENSE)
