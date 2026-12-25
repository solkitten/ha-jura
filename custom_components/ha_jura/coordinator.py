"""Separate UDP live status from infrequent authenticated TCP counter polling."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from homeassistant.const import CONF_HOST
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from jura_connect import load_profile

from .const import CONF_PIN, CONF_TOKEN, CONF_PROFILE, STATUS_INTERVAL, STATS_INTERVAL, STATS_RETRY_INTERVAL
from .protocol import AuthError, poll_status, read_statistics


_LOGGER = logging.getLogger(__name__)


class StatusCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, profile):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name="Jura live status", update_interval=STATUS_INTERVAL)
        self.host = entry.data[CONF_HOST]
        self.profile = profile

    async def _async_update_data(self):
        try:
            status = await self.hass.async_add_executor_job(poll_status, self.host)
        except (OSError, ValueError, RuntimeError):
            raise UpdateFailed("Jura status unavailable") from None
        if status.profile_code != self.profile.code:
            raise UpdateFailed("Jura model at configured IP changed")
        return status


class StatsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, profile, status):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name="Jura statistics", update_interval=STATS_RETRY_INTERVAL)
        self.entry = entry
        self.profile = profile
        self.status = status

    async def _async_update_data(self):
        # A fresh UDP check before opening any authenticated TCP session.
        try:
            live = await self.hass.async_add_executor_job(poll_status, self.entry.data[CONF_HOST])
            if live.profile_code != self.entry.data[CONF_PROFILE]:
                raise UpdateFailed("Jura model at configured IP changed")
            if live.running or live.state in ("heating", "rinsing"):
                # V2 still reports wifi_configuration immediately after pairing.
                # Retry shortly instead of leaving counters empty for 10 minutes.
                self.update_interval = STATS_RETRY_INTERVAL
                return self.data or {}
            result = await self.hass.async_add_executor_job(
                read_statistics, self.entry.data[CONF_HOST], self.entry.data[CONF_PIN],
                self.entry.data[CONF_TOKEN], self.profile,
            )
            self.update_interval = STATS_INTERVAL
            return result
        except AuthError:
            # Credentials refused: avoid rapid auth retries.
            self.update_interval = STATS_INTERVAL
            raise UpdateFailed("Jura pairing rejected (close J.O.E. or re-add the integration)") from None
        except (OSError, ValueError, RuntimeError):
            raise UpdateFailed("Jura statistics unavailable") from None


@dataclass
class Runtime:
    status: StatusCoordinator
    statistics: StatsCoordinator


async def make_runtime(hass, entry):
    profile = await hass.async_add_executor_job(load_profile, entry.data[CONF_PROFILE])
    status = StatusCoordinator(hass, entry, profile)
    return Runtime(status, StatsCoordinator(hass, entry, profile, status))
