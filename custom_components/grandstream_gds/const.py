"""Constants for the Grandstream GDS integration."""

DOMAIN = "grandstream_gds"
PLATFORMS = ["button", "camera", "sensor"]

CONF_REMOTE_PIN = "remote_pin"
CONF_REMOTE_PIN_2 = "remote_pin_2"
CONF_ENABLE_DOOR_2 = "enable_door_2"
CONF_RTSP_PORT = "rtsp_port"
CONF_STREAM = "stream"
CONF_VERIFY_SSL = "verify_ssl"
CONF_WEBHOOK_ID = "webhook_id"

DEFAULT_NAME = "Grandstream GDS"
DEFAULT_PORT = 443
DEFAULT_RTSP_PORT = 554
DEFAULT_STREAM = 4

EVENT_GDS = "grandstream_gds_event"
SIGNAL_EVENT = "grandstream_gds_event_{entry_id}"
