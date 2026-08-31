# Changelog

All notable user-visible changes are documented here.

## [1.0.1] - 2026-08-31

### Fixed

- Initialize Home Assistant Lovelace card helpers before creating the native camera card, so camera
  rendering no longer depends on a dashboard having been opened previously.
- Handle the trailing comma that the GDS adds to a single numeric doorbell destination while
  preserving significant characters in generic SIP user identifiers.
- Normalize automatically discovered and configured doorbell call destinations.
- Redact the SIP authentication password from Home Assistant diagnostic exports.

### Changed

- Bump the intercom frontend and global loader to version 54.
- Add regression coverage for GDS destination serialization and SIP broadcast routing.
- Split user documentation, release history and development status into dedicated files.

## [1.0.0] - 2026-08-31

### Added

- Home Assistant config and options flows with automatic HTTPS, RTSP, door and SIP discovery.
- Camera, door, alarm, temperature, diagnostic and event entities.
- Event webhooks, authenticated snapshots and Home Assistant Media storage.
- Direct SIP registration and bidirectional browser audio without an external PBX.
- Incoming and outgoing call handling, called-number routing, broadcasts and first-answer ownership.
- Visual intercom card, ringtone, configurable global popup and automatic dashboard navigation.
- HACS metadata, redacted diagnostics, documentation and automated tests.

