"""Constants for the Golmar Intercom integration."""

from __future__ import annotations

DOMAIN = "golmar"
PLATFORMS = ["button"]

MANUFACTURER = "Golmar"
MODEL = "ART 7W / G2Call+"

CONF_MONITOR_IP = "monitor_ip"
CONF_CLOUD_HOST = "cloud_host"
CONF_OAC_CACHE_TTL = "oac_cache_ttl_s"
CONF_MAX_UNLOCKS_PER_HOUR = "max_unlocks_per_hour"
CONF_MIN_SECONDS_BETWEEN_UNLOCKS = "min_seconds_between_unlocks"
CONF_REQUEST_TIMEOUT = "request_timeout_s"
CONF_MONITOR_RETRY_DELAY = "monitor_retry_delay_s"

DEFAULT_CLOUD_HOST = "golmar.qvcloud.net"
DEFAULT_OAC_CACHE_TTL = 300
DEFAULT_MAX_UNLOCKS_PER_HOUR = 10
DEFAULT_MIN_SECONDS_BETWEEN_UNLOCKS = 5
DEFAULT_REQUEST_TIMEOUT = 10.0
DEFAULT_MONITOR_RETRY_DELAY = 8.0

SERVICE_OPEN_GATE = "open_gate"
ATTR_REASON = "reason"
