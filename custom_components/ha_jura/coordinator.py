"""Separate UDP live status from infrequent authenticated TCP counter polling."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from homeassistant.const import CONF_HOST
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from jura_connect import load_profile

from .const import DOMAIN, CONF_PIN, CONF_TOKEN, CONF_PROFILE, STATUS_INTERVAL, STATS_INTERVAL, STATS_RETRY_INTERVAL
from .protocol import AuthError, poll_status, read_statistics


_LOGGER = logging.getLogger(__name__)


class StatusCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, profile):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name="Jura live status", update_interval=STATUS_INTERVAL)
        self.host = entry.data[CONF_HOST]
        self.profile = profile
        self.store = Store(hass, 1, alerts_storage_key(entry))
        self.last_alerts = None
        self.last_alerts_saved_at = None

    async def async_restore(self):
        cached = await self.store.async_load()
        if cached is not None:
            self.last_alerts = tuple(cached["alerts"])
            self.last_alerts_saved_at = cached["saved_at"]

    @property
    def alerts_cached(self):
        return not self.last_update_success or self.data is None or self.data.alerts is None

    async def _async_update_data(self):
        try:
            status = await self.hass.async_add_executor_job(poll_status, self.host)
        except (OSError, ValueError, RuntimeError):
            raise UpdateFailed("Jura status unavailable") from None
        if status.profile_code != self.profile.code:
            raise UpdateFailed("Jura model at configured IP changed")
        if status.alerts is not None and status.alerts != self.last_alerts:
            # Progress frames lack the alert bank. Keep the last actual bank,
            # and write only when it changes so idle polling does not churn disk.
            self.last_alerts = status.alerts
            self.last_alerts_saved_at = dt_util.utcnow().isoformat()
            await self.store.async_save({"alerts": list(status.alerts),
                                         "saved_at": self.last_alerts_saved_at})
        return status


class StatsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, profile, status):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name="Jura statistics", update_interval=STATS_RETRY_INTERVAL)
        self.entry = entry
        self.profile = profile
        self.status = status
        self.store = Store(hass, 1, statistics_storage_key(entry))
        self.last_read = None

    async def async_restore(self):
        cached = await self.store.async_load()
        if cached is not None:
            self.data = cached["values"]
            self.last_read = dt_util.parse_datetime(cached["last_read"])

    async def _async_update_data(self):
        # A fresh UDP check before opening any authenticated TCP session.
        try:
            live = await self.hass.async_add_executor_job(poll_status, self.entry.data[CONF_HOST])
            if live.profile_code != self.entry.data[CONF_PROFILE]:
                raise UpdateFailed("Jura model at configured IP changed")
            if live.running or live.state in ("heating", "rinsing", "off"):
                # V2 still reports wifi_configuration immediately after pairing.
                # Retry shortly instead of leaving counters empty for 10 minutes.
                self.update_interval = STATS_RETRY_INTERVAL
                return self.data or {}
            result = await self.hass.async_add_executor_job(
                read_statistics, self.entry.data[CONF_HOST], self.entry.data[CONF_PIN],
                self.entry.data[CONF_TOKEN], self.profile,
            )
            # A partial TCP read must not erase the other banks. The percentage
            # bank was read successfully, so omitted percentages are not applicable.
            values = {k: v for k, v in (self.data or {}).items() if not k.endswith("_percent")}
            values.update(result)
            read_at = dt_util.utcnow()
            await self.store.async_save({"values": values, "last_read": read_at.isoformat()})
            self.last_read = read_at
            self.update_interval = STATS_INTERVAL
            return values
        except AuthError:
            # Credentials refused: avoid rapid auth retries.
            self.update_interval = STATS_INTERVAL
            raise UpdateFailed("Jura pairing rejected (close J.O.E. or re-add the integration)") from None
        except (OSError, ValueError, RuntimeError):
            raise UpdateFailed("Jura statistics unavailable") from None


def alerts_storage_key(entry):
    return f"{DOMAIN}.{entry.entry_id}.alerts"


def statistics_storage_key(entry):
    return f"{DOMAIN}.{entry.entry_id}.statistics"


@dataclass
class Runtime:
    status: StatusCoordinator
    statistics: StatsCoordinator


async def make_runtime(hass, entry):
    profile = await hass.async_add_executor_job(load_profile, entry.data[CONF_PROFILE])
    status = StatusCoordinator(hass, entry, profile)
    statistics = StatsCoordinator(hass, entry, profile, status)
    await status.async_restore()
    await statistics.async_restore()
    return Runtime(status, statistics)
