# Grandstream GDS37xx for Home Assistant

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jipem01&repository=grandstream-gds-ha&category=integration)

Local Home Assistant integration for Grandstream GDS37xx door systems.

## V1.0 features

- UI configuration flow with Grandstream challenge/response login validation.
- automatic retrieval of remote door PINs and Door 2 detection from the authenticated GDS,
  with a manual PIN fallback for firmware that masks sensitive settings.
- automatic endpoint detection in this order: verified HTTPS, HTTPS without certificate
  validation, then HTTP; RTSP port and dedicated RTSP password are read from the GDS.
- three camera entities exposing RTSP streams 1, 2, and 3 so unused streams can be disabled
  in Home Assistant.
- automatic discovery of GDS devices announced through Bonjour/mDNS, with manual setup retained.
- Door 1 opening button using the dedicated challenge, ID code, remote PIN, and password flow.
- optional Door 2 button with a separate remote PIN when `ALMOUT1/COM1` controls a second door.
- RTSP camera entity with authenticated JPEG snapshots.
- local Home Assistant webhook receiving GDS GET or POST event notifications.
- `grandstream_gds_event` event and sensors for the last raw event, successful door opening,
  user/card that opened the door, and SIP/phone call.
- `grandstream_gds.configure_event_notifications` action to program the GDS event destination.
- redacted Home Assistant diagnostics that never include passwords, remote PINs, or the webhook token.
- optional authenticated JPEG captures for doorbell, door opening, call, motion, and alarm
  events, stored in the Home Assistant Media browser.
- live status entities for both alarm inputs, alarm output, both doors, tamper alarm,
  SIP registration, and internal temperature
- separate `Calling` and `Ringing` binary sensors for simple call automations
- diagnostic firmware and uptime sensors (disabled by default)
- one action to configure NTP and align the GDS time zone/daylight-saving setting with Home Assistant.
- direct incoming and outgoing intercom calls without Asterisk or another PBX, with browser controls,
  first-answer ownership, ringtone, dashboard navigation, and a configurable global popup.
- direct SIP registrar/listener with `OPTIONS`, `REGISTER`, `INVITE`, `ACK`,
  `CANCEL`, and `BYE` handling, registered-device tracking, G.711 SDP negotiation, and RTP
  receive diagnostics.

## Implementation and test status

This section is updated with each functional iteration so the current state does not depend
on the development conversation.

### Validated on a real GDS3710

- Configuration flow and Grandstream challenge/response authentication.
- Automatic HTTPS/HTTP detection and retrieval of door, PIN, and RTSP settings.
- Door 1 opening from Home Assistant.
- All three RTSP camera entities and JPEG snapshots.
- HTTP event webhook and the Last event sensor.
- Internal temperature retrieval on firmware 1.0.13.9.
- Direct SIP UDP listener on Home Assistant and `OPTIONS` responses.
- Optional SIP Digest authentication for GDS registration. Configure the same authentication
  username and password in the integration's **Direct SIP server** options and in the selected
  GDS SIP account; leave the option disabled only for an intentionally unauthenticated LAN setup.
  This has been validated on a GDS3710: registration succeeds with matching credentials and is
  rejected when either the username or the password is incorrect.
- GDS SIP registration and the Registered SIP devices entity.
- Incoming `INVITE`, `100 Trying`, `180 Ringing`, SDP answer, and RTP reception.
- G.711 PCMU audio received from the GDS microphone; packet and byte counters increase
  during a real call.
- PCMU RTP audio sent from Home Assistant and heard through the GDS loudspeaker using the
  configurable test-tone action.
- The intercom card camera remains visible while the Door 1 action is triggered.
- Native Home Assistant live-camera embedding loads more responsively than the initial direct
  proxy-stream image.
- Native camera display remains stable through the tested card controls and dashboard use.
- All three camera entities display thumbnails and their RTSP live streams work after sharing
  serialized JPEG previews through the 30-second cache.
- The optional Door 2 button is displayed when configured and successfully opens the real
  second door/output from the intercom card.
- Firefox mobile over reverse-proxied HTTPS/WSS validates camera display, answer, full-duplex
  audio, microphone toggle, door opening without video loss, hang-up, and microphone release.
- Firefox Android also starts the card ringtone on the first incoming call without requiring a
  preliminary tap on the card in the tested configuration.
- Backgrounding Firefox mobile during an active call releases the client and triggers the
  expected automatic GDS hang-up after the 15-second grace period.
- A physical GDS3710 doorbell press produces a direct SIP incoming-call event in Home
  Assistant with the real GDS source address and caller identity.
- A physical SIP doorbell press captures one authenticated JPEG, stores it in the Home
  Assistant Media browser, and fires `grandstream_gds_snapshot_saved`.
- Incoming SIP events expose the GDS caller number and the selected destination through
  `from_number`, `called_number`, `request_uri`, and `to`; destinations `1004` and `3333`
  were validated while the GDS caller identity consistently remained `1000`.
- Card routing is validated: an empty `called_numbers` filter accepts every call, a populated
  filter accepts its assigned destinations, and the configured broadcast number reaches all
  cards regardless of their individual filters.
- The GDS HTTP `call` command accepts destination `1004` on firmware 1.0.13.9 and produces a
  confirming SIP `INVITE` to Home Assistant within a fraction of a second.
- The visual card editor clearly marks optional overrides, uses native domain-filtered Home
  Assistant entity pickers, and has validated focus spacing/layout.
- Per-button icon selection and text visibility work in the visual editor; Door 1 and Door 2
  labels can be customized independently. Both door controls are optional: clearing either door
  entity in the **Advanced** tab removes its button from the card. The camera is optional as well;
  clearing its entity removes the complete video area instead of leaving an empty placeholder.
- Live GDS microphone audio is decoded and heard in the browser through the
  intercom card and Home Assistant's authenticated WebSocket.
- Live browser microphone audio is encoded as PCMU, transported through Home Assistant's
  authenticated WebSocket, wrapped in RTP, and heard through the GDS loudspeaker.
- End-to-end bidirectional audio works during a real direct SIP call without a PBX.
- Hang up from the intercom card ends the real call, clears the Calling entity, and
  reports the Call ended event.
- Hang up stops browser audio capture and releases the microphone permission indicator.
- Leaving the intercom card releases the microphone; if no media client reconnects within
  15 seconds, Home Assistant hangs up the GDS and clears the call.
- Active SIP registration leases survive a Home Assistant restart and the Registered SIP
  devices entity is restored without waiting for a new GDS `REGISTER`.
- Reject ends a real incoming call before answer, clears the Ringing entity, and leaves the
  Calling entity inactive.
- A second call immediately after Reject works normally, including bidirectional browser
  audio and Hang up.
- The integration-managed popup opens from a Lovelace view without an intercom card, displays
  the configured camera and controls, supports bidirectional audio, and closes correctly after
  hang-up from either side. It remains functional after browser and Home Assistant restarts.
- When another browser answers first, the remaining popup briefly shows that the call was taken
  elsewhere and then closes automatically after 5 seconds. A final local-ownership check keeps
  the popup open on the browser that actually answered.
- Automatic navigation to the intercom dashboard is validated, including clean navigation out
  of Lovelace edit mode without retaining `?edit=1`.
- Called-number routing and the broadcast destination are validated. An unknown destination was
  rejected by the real GDS call path without opening a popup or card; a missing destination is
  rejected by the tested SIP protocol but cannot be generated from the current GDS UI.
- The complete incoming-call regression path is validated: answer, full-duplex audio, microphone
  and listening controls, both doors during a call, rejection, both hang-up directions, and
  immediate consecutive calls.
- The complete outgoing-call regression path is validated from the card and popup, including
  automatic GDS answer, full-duplex audio, both hang-up directions, immediate redial, and absence
  of a recurring SIP 486 busy state.
- Ringtone playback with audio already authorized and background-tab operation are validated on
  Firefox Desktop. Firefox Android playback on the first incoming call is also validated.
- Firefox Desktop permission renewal is validated: when Firefox asks for microphone access again,
  granting it restores browser-to-GDS audio normally.
- Camera entities, both door controls, doorbell event snapshots, SIP registration persistence, and
  normal GDS Web-session timeout behavior are validated. The observed Web UI logout follows the
  GDS's own configured timeout rather than polling from Home Assistant.
- Automatic Lovelace resource registration is validated without a duplicate global module load:
  the card is available after restart without a manually maintained JavaScript resource. The
  four-tab visual editor (**General**, **Calls**, **Buttons**, **Advanced**) also works in Home
  Assistant.
- After loading frontend version 54 with a forced browser refresh, visible cards immediately
  reflect both Ringing and Calling state transitions and switch their contextual call button.
- First-answer ownership is validated across PC and phone: the answering browser retains audio and
  hang-up controls, the other browser cannot take over the call, and its popup closes automatically
  after the five-second informational delay.
- Live browser route registration is validated on the real GDS3710: a supported number rings the
  expected Home Assistant clients, while an unsupported number is rejected before Ringing and the
  call terminates on the GDS without opening a card or popup.
- Frontend version 53 was validated in a fresh browser context: its globally injected loader starts
  before any intercom card is rendered, inventories the saved Lovelace dashboards, discovers the
  target card, and navigates to its view on an incoming call without requiring that view to have
  been opened previously.
- Combined navigation and popup fallback are validated: a compatible card becoming visible after
  navigation suppresses the integration-managed popup, while a deliberately hidden target card
  causes the popup to open after the 1.5-second safety delay.
- Multi-account selection works on the current GDS setup: active account definitions are read
  without their secrets, SIP Server IP/FQDN and SIP User ID are matched to received registrations,
  and an advanced manual account override remains available for genuine ambiguity.

### Implemented, awaiting or requiring more real-device testing

- The discovered GDS doorbell destination tolerates the trailing comma that the device adds to its
  comma-separated HTTP configuration value (for example `1003,`). Because some firmware may carry
  this delimiter into the SIP Request-URI, the same compatibility rule is applied only to a numeric
  extension followed by one comma; generic SIP user identifiers remain exact. This production fix
  requires confirmation on the affected instance.
- Frontend version 54 explicitly initializes Home Assistant's native Lovelace card helpers when the
  global loader runs before any dashboard, preventing the camera card from depending on a previous
  Lovelace render. This regression fix requires one fresh-browser camera retest.
- Automatic discovery of the GDS doorbell call destination (`P10462`). The
  event-notification configuration action can populate a default destination only when the
  GDS field is empty; real-device validation is still required. This is the destination used
  by doorbell calls toward HA, not the account used by HA to call the GDS.
- Native Home Assistant live-camera reconnection after network interruption and extended
  long-duration use.
- Less common or malformed SIP `CANCEL`/`BYE` transaction sequences beyond the validated normal
  incoming, outgoing, rejection and consecutive-call paths.
- Event-category snapshots for door opening, calls, motion, and alarms use the validated capture
  pipeline but still need one real payload from each category to confirm classification.
- Remote-PIN retrieval depends on whether the installed firmware returns the value; the manual
  fallback is implemented and validated when the value is masked.
- Final mapping of enriched door-opening, user/card, alarm, tamper and motion payloads after real
  examples of each event have been collected.
- SNMP temperature/health discovery on firmware variants other than the tested GDS3710; broader
  SNMP details are waiting for Grandstream's response.
- NTP, time-zone and daylight-saving configuration on the physical device.
- Automatic discovery on additional representative GDS network configurations.
- Rejection when a known destination has no currently connected eligible browser is implemented
  through live WebSocket route leases but still needs an explicit real disconnected-client test.
- Additional multi-account combinations remain post-V1 tests: disabled accounts, an unreachable
  unrelated server, FQDN-to-IP equivalence, two accounts pointing to HA, and the advanced manual
  override. The implemented V1 behavior is deterministic and retains a safe manual fallback.
- Expired persisted SIP leases are discarded by the implementation and covered by an automated
  restoration test; a physical GDS/HA offline-expiry sequence remains useful real-device coverage.

### Still to develop or complete

#### Required for V1

- Perform one clean-install/HACS upgrade smoke test against the reviewed V1 candidate.

#### Later or broader routing work

- Extend the automatic GDS configuration flow in a 1.x release so it can generate or accept a SIP
  secret and write the same value to the selected GDS SIP account and Home Assistant. V1 already
  supports optional manually configured SIP Digest authentication and retains an explicitly
  selected unauthenticated LAN mode. A masked or empty value returned by the GDS must never be
  interpreted as proof that no password is configured.
- Automatically configure from Home Assistant all GDS settings required by the integration,
  while showing the proposed changes and leaving unrelated GDS settings untouched.
- Add many-to-many call routing based on the number entered on the GDS keypad: each called
  number can target one or more Home Assistant users or client terminals, and each user or
  terminal can subscribe to several called numbers.
- Allow two registered Home Assistant clients to call each other, independently of a GDS
  door-station call.
- Add a configurable unanswered-call timeout. When eligible clients are connected but nobody
  answers before the deadline, Home Assistant should play a configurable announcement toward the
  GDS (for example, that nobody is available to answer) and then terminate the SIP call cleanly.
- Replace the immediate silent rejection of an unknown destination with an optional configurable
  announcement such as “This number is not valid.” To transmit audio, Home Assistant must briefly
  answer the SIP call, establish RTP, play the announcement toward the GDS, and then hang up; a SIP
  `404 Not Found` response alone cannot carry the message.
- Define precedence and fallback rules when a user has several clients, a shared tablet serves
  several users, or a target reconnects while an incoming call is still pending.
- Harden SIP transactions with full UDP retransmission rules, additional dialog-routing cases,
  clearer progress/failure feedback, and recovery from malformed or interrupted calls.
- Complete PCMA browser decoding and improve buffering, packet-loss, jitter, and RTP quality
  handling beyond the current working PCMU path.
- Support outbound PCMA audio in addition to the current PCMU test path.
- Optionally replace the working authenticated WebSocket audio bridge with browser WebRTC if
  broader latency or reliability testing demonstrates a material benefit.
- Add broader automated Home Assistant integration tests and packaging/release validation.

## Installation

Use the **Open in HACS** button above, or add this repository as a custom HACS integration repository. Restart Home Assistant, then go to **Settings → Devices & services → Add integration** and search for **Grandstream GDS37xx**.

The GDS must allow HTTP API remote door opening in **Challenge + Response** mode. Use a Home Assistant URL reachable from the GDS when running the notification configuration action.

Door 2 is deliberately opt-in. Enable it only when the GDS3710 `ALMOUT1` feature is configured as **Open Door**; otherwise that output may be used for an alarm. Grandstream documents Door 2 support from firmware 1.0.5.2.

Initial status is read once at startup. Event-driven states then use the webhook so the
integration does not repeatedly invalidate an administrator Web UI session. SNMP is used
only for diagnostics that event notifications cannot provide.

## Suggested test order

1. Add the integration and verify authentication.
2. Test the **Open Door 1** button while physically monitoring the entrance.
3. If configured, test **Open Door 2** in the same way.
4. Test the camera stream and snapshot.
5. Run `grandstream_gds.configure_event_notifications`, press the doorbell, then inspect the Last event sensor and `grandstream_gds_event` event.

The same action accepts the optional `default_call_number` field. When supplied, the
integration writes it to the GDS doorbell destination (`P10462`) only if that field is empty.
An existing destination is preserved. This value controls calls initiated by the doorbell;
direct calls from the Lovelace card instead use the SIP Contact registered by the GDS.

Firmware variants can return different event payloads; additional real payloads will guide more
specific event entities in later releases.

The webhook URL contains a secret token. Do not publish or include it in bug reports. The integration removes that token from entity attributes and Home Assistant events.

For detailed access and call sensors, configure this **URL Template** in the GDS Event Notification page:

```json
{"mac":"${MAC}","event":"${TYPE}","message":"${WARNING_MSG}","date":"${DATE}","card_id":"${CARDID}","sip_number":"${SIPNUM}","username":"${USERNAME}","door":"${DOOR_NUM}"}
```

The shorter default template remains accepted, but it cannot identify the user, card, called SIP number, or door.

## Event snapshots

Open the integration entry, select **Configure**, then enable snapshots separately for
doorbell presses, successful door openings, calls, motion detections, and alarms. All options
are disabled by default.

When an enabled event arrives, Home Assistant retrieves the JPEG through the authenticated
GDS snapshot API and saves it under **Media → My media → grandstream_gds**. The GDS does
not need anonymous LiveView, an FTP server, or email snapshot delivery. A
`grandstream_gds_snapshot_saved` event is also fired with the Media content ID.

## Direct SIP status

The integration deliberately targets direct GDS SIP rather than Asterisk. It can currently
register the GDS, authenticate registrations optionally with SIP Digest, receive, reject, answer,
place and hang up calls, negotiate G.711, and exchange bidirectional PCMU audio with browsers.
Video remains on the existing RTSP camera while authenticated Home Assistant WebSockets carry
browser audio and controls through HA or its HTTPS reverse proxy. WebRTC remains only a possible
future media transport if broader testing demonstrates a need.

## Intercom card

After restarting Home Assistant, the integration automatically loads its bundled card and global
incoming-call popup on every Lovelace view. No manual JavaScript resource is required. If an older
test version was added under **Settings → Dashboards → Resources**, it can now be removed; the
module safely tolerates it during migration. Add the card through the visual card picker or use
the following YAML, replacing the entity IDs with those created on your instance:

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

If `called_numbers` is omitted or empty, the card accepts every call. If one or more numbers
are configured, the card accepts only those destinations plus the integration-wide broadcast
number. A broadcast call therefore reaches every card regardless of its individual filter.
With `incoming_presentation: navigate`, an incoming call routed to this card navigates the
current Home Assistant browser to the view containing the card. The card editor
only controls navigation; global popup display is configured centrally in the integration options
to avoid competing or duplicate popup configurations. Stored view destinations are normalized to
their pathname: Lovelace editor parameters such as `?edit=1` and URL fragments are never replayed
during automatic navigation.
The globally injected frontend loader inventories saved Lovelace dashboards before any intercom
card is rendered and refreshes that inventory after Lovelace changes. A browser-local record remains
only as a fallback for dynamically generated configurations. Event and route subscriptions are
recreated after a Home Assistant restart or WebSocket reconnection.

For a popup independent of every dashboard card, open **Settings → Devices & services →
Grandstream GDS37xx → Configure → Incoming-call popup**. The integration-level popup options
control whether it opens, its accepted called numbers, camera stream, ringtone and volume,
ringtone repetition, per-button text visibility, all call/audio/door button icons, and the labels
of both door buttons. A separate advanced section provides optional overrides for the camera,
both door buttons, ringing and calling entities, and the GDS SIP account; empty overrides keep
automatic discovery. The
popup can also be suppressed when a visible card for the same GDS accepts the incoming called
number; a card routed to another number does not suppress it. An
empty called-number value accepts all destinations. The frontend resource reads this configuration
directly and can therefore open the popup on any Lovelace view, even if the intercom card has never
been displayed.

The browser page must use HTTPS to obtain microphone permission, except on browser-defined local
secure contexts. Firefox Desktop and Firefox Android have been validated through reverse-proxied
HTTPS/WSS, including background-tab ringtone behavior and renewed microphone permission. Other
browsers, Fully Kiosk, and direct non-proxied Home Assistant HTTPS remain broader compatibility
tests rather than V1 blockers.

## Development and license

The project is licensed under the [MIT License](LICENSE). Contributions may use AI-assisted development tools, including ChatGPT and Codex. Contributors remain responsible for reviewing, testing, licensing, and the security of submitted code.
