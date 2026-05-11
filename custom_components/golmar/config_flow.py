"""Config flow for the Golmar Intercom integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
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
)
from .golmar_client import (
    GolmarAuthError,
    GolmarClient,
    GolmarConnectionError,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Required(CONF_MONITOR_IP): str,
        vol.Optional(CONF_CLOUD_HOST, default=DEFAULT_CLOUD_HOST): str,
    }
)


class GolmarConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Golmar Intercom."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            cloud_host = user_input.get(CONF_CLOUD_HOST, DEFAULT_CLOUD_HOST)
            monitor_ip = user_input[CONF_MONITOR_IP]
            unique_id = f"{cloud_host}::{monitor_ip}"
            await self.async_set_unique_id(unique_id)
            self._abort_if_unique_id_configured()

            session = async_get_clientsession(self.hass)
            client = GolmarClient(
                session,
                cloud_host=cloud_host,
                monitor_ip=monitor_ip,
                username=user_input[CONF_USERNAME],
                password=user_input[CONF_PASSWORD],
            )
            try:
                await client.validate_credentials()
            except GolmarAuthError:
                errors["base"] = "invalid_auth"
            except GolmarConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Golmar setup")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(
                    title=f"Golmar ({monitor_ip})",
                    data={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_MONITOR_IP: monitor_ip,
                        CONF_CLOUD_HOST: cloud_host,
                    },
                )

        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return GolmarOptionsFlow(config_entry)


class GolmarOptionsFlow(config_entries.OptionsFlow):
    """Options for tuning rate limits and timeouts."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_OAC_CACHE_TTL,
                    default=opts.get(CONF_OAC_CACHE_TTL, DEFAULT_OAC_CACHE_TTL),
                ): vol.All(int, vol.Range(min=60, max=3600)),
                vol.Optional(
                    CONF_MAX_UNLOCKS_PER_HOUR,
                    default=opts.get(
                        CONF_MAX_UNLOCKS_PER_HOUR, DEFAULT_MAX_UNLOCKS_PER_HOUR
                    ),
                ): vol.All(int, vol.Range(min=1, max=60)),
                vol.Optional(
                    CONF_MIN_SECONDS_BETWEEN_UNLOCKS,
                    default=opts.get(
                        CONF_MIN_SECONDS_BETWEEN_UNLOCKS,
                        DEFAULT_MIN_SECONDS_BETWEEN_UNLOCKS,
                    ),
                ): vol.All(int, vol.Range(min=1, max=60)),
                vol.Optional(
                    CONF_REQUEST_TIMEOUT,
                    default=opts.get(
                        CONF_REQUEST_TIMEOUT, DEFAULT_REQUEST_TIMEOUT
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=60.0)),
                vol.Optional(
                    CONF_MONITOR_RETRY_DELAY,
                    default=opts.get(
                        CONF_MONITOR_RETRY_DELAY, DEFAULT_MONITOR_RETRY_DELAY
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=30.0)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
