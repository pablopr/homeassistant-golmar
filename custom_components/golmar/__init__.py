"""The Golmar Intercom integration."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    ATTR_REASON,
    CONF_CLOUD_HOST,
    CONF_MAX_UNLOCKS_PER_HOUR,
    CONF_MIN_SECONDS_BETWEEN_UNLOCKS,
    CONF_MONITOR_IP,
    CONF_MONITOR_RETRY_DELAY,
    CONF_OAC_CACHE_TTL,
    CONF_REQUEST_TIMEOUT,
    DEFAULT_CLOUD_HOST,
    DEFAULT_MAX_UNLOCKS_PER_HOUR,
    DEFAULT_MIN_SECONDS_BETWEEN_UNLOCKS,
    DEFAULT_MONITOR_RETRY_DELAY,
    DEFAULT_OAC_CACHE_TTL,
    DEFAULT_REQUEST_TIMEOUT,
    DOMAIN,
    PLATFORMS,
    SERVICE_OPEN_GATE,
)
from .golmar_client import (
    GolmarClient,
    GolmarError,
    GolmarRateLimitError,
)

_LOGGER = logging.getLogger(__name__)

OPEN_GATE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_REASON, default="service"): cv.string,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a Golmar config entry."""
    session = async_get_clientsession(hass)
    opts = entry.options
    data = entry.data

    client = GolmarClient(
        session,
        cloud_host=data.get(CONF_CLOUD_HOST, DEFAULT_CLOUD_HOST),
        monitor_ip=data[CONF_MONITOR_IP],
        username=data[CONF_USERNAME],
        password=data[CONF_PASSWORD],
        oac_cache_ttl_s=opts.get(CONF_OAC_CACHE_TTL, DEFAULT_OAC_CACHE_TTL),
        max_unlocks_per_hour=opts.get(
            CONF_MAX_UNLOCKS_PER_HOUR, DEFAULT_MAX_UNLOCKS_PER_HOUR
        ),
        min_seconds_between_unlocks=opts.get(
            CONF_MIN_SECONDS_BETWEEN_UNLOCKS, DEFAULT_MIN_SECONDS_BETWEEN_UNLOCKS
        ),
        request_timeout_s=opts.get(CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT),
        monitor_retry_delay_s=opts.get(
            CONF_MONITOR_RETRY_DELAY, DEFAULT_MONITOR_RETRY_DELAY
        ),
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = client
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Register the open_gate service once. Subsequent entries reuse it.
    if not hass.services.has_service(DOMAIN, SERVICE_OPEN_GATE):

        async def _handle_open_gate(call: ServiceCall) -> None:
            reason = call.data.get(ATTR_REASON, "service")
            errors: list[str] = []
            for client_obj in hass.data.get(DOMAIN, {}).values():
                try:
                    await client_obj.open_gate(reason=reason)
                except GolmarRateLimitError as e:
                    errors.append(f"rate limited: {e}")
                except GolmarError as e:
                    errors.append(str(e))
            if errors:
                raise HomeAssistantError("; ".join(errors))

        hass.services.async_register(
            DOMAIN,
            SERVICE_OPEN_GATE,
            _handle_open_gate,
            schema=OPEN_GATE_SCHEMA,
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_OPEN_GATE)
            hass.data.pop(DOMAIN, None)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
