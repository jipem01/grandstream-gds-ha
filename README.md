# Grandstream GDS37xx for Home Assistant

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jipem01&repository=grandstream-gds-ha&category=integration)

Experimental local Home Assistant integration for Grandstream GDS37xx door systems.

## V0.1 features

- UI configuration flow with Grandstream challenge/response login validation.
- automatic discovery of GDS devices announced through Bonjour/mDNS, with manual setup retained.
- Door 1 opening button using the dedicated challenge, ID code, remote PIN, and password flow.
- optional Door 2 button with a separate remote PIN when `ALMOUT1/COM1` controls a second door.
- RTSP camera entity with authenticated JPEG snapshots.
- local Home Assistant webhook receiving GDS GET or POST event notifications.
- `grandstream_gds_event` event and a **Last event** sensor retaining the raw payload.
- `grandstream_gds.configure_event_notifications` action to program the GDS event destination.

## Installation

Use the **Open in HACS** button above, or add this repository as a custom HACS integration repository. Restart Home Assistant, then go to **Settings → Devices & services → Add integration** and search for **Grandstream GDS37xx**.

The GDS must allow HTTP API remote door opening in **Challenge + Response** mode. Use a Home Assistant URL reachable from the GDS when running the notification configuration action.

Door 2 is deliberately opt-in. Enable it only when the GDS3710 `ALMOUT1` feature is configured as **Open Door**; otherwise that output may be used for an alarm. Grandstream documents Door 2 support from firmware 1.0.5.2.

## Suggested test order

1. Add the integration and verify authentication.
2. Test the **Open Door 1** button while physically monitoring the entrance.
3. If configured, test **Open Door 2** in the same way.
4. Test the camera stream and snapshot.
5. Run `grandstream_gds.configure_event_notifications`, press the doorbell, then inspect the Last event sensor and `grandstream_gds_event` event.

This is an early test release. Firmware variants can return different event payloads; captured payloads will guide more specific entities in later releases.

## Development and license

The project is licensed under the [MIT License](LICENSE). Contributions may use AI-assisted development tools, including ChatGPT and Codex. Contributors remain responsible for reviewing, testing, licensing, and the security of submitted code.
