"""Data update coordinator for the MEO Fiber Gateway integration."""

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONSIDER_HOME,
    CONF_INCLUDE_LAN,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LEASES_INTERVAL,
)
from .router import CannotConnect, InvalidAuth, Lease, RouterData, get_router_data

_LOGGER = logging.getLogger(__name__)

type FGWConfigEntry = ConfigEntry[FGWCoordinator]


async def async_read_router(
    hass: HomeAssistant,
    data: Mapping[str, Any],
    known_leases: dict[str, Lease] | None = None,
) -> RouterData:
    """Read the router, using one connection at a time.

    The DHCP table, which is slow to read, is skipped if known_leases is given.
    """
    lock: asyncio.Lock = hass.data.setdefault(DOMAIN, asyncio.Lock())
    async with lock:
        return await hass.async_add_executor_job(
            get_router_data,
            data[CONF_HOST],
            data[CONF_PORT],
            data[CONF_USERNAME],
            data[CONF_PASSWORD],
            known_leases,
        )


class FGWCoordinator(DataUpdateCoordinator[set[str]]):
    """Poll the router. The data is the set of MAC addresses considered home."""

    config_entry: FGWConfigEntry
    router_data: RouterData

    def __init__(self, hass: HomeAssistant, entry: FGWConfigEntry) -> None:
        """Initialize the coordinator."""
        options = entry.options
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(
                seconds=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self._consider_home = timedelta(
            seconds=options.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME)
        )
        self._include_lan = options.get(CONF_INCLUDE_LAN, False)
        self._leases_read: datetime | None = None
        self._last_seen: dict[str, datetime] = {}
        self._last_success: datetime | None = None
        self._poll_failed = False

    async def _async_update_data(self) -> set[str]:
        """Fetch the connected devices from the router."""
        now = dt_util.utcnow()
        known_leases: dict[str, Lease] | None = {}
        if self._include_lan:
            if self._leases_read and now - self._leases_read < timedelta(
                seconds=LEASES_INTERVAL
            ):
                known_leases = self.router_data.leases
            else:
                known_leases = None
        try:
            self.router_data = await async_read_router(
                self.hass, self.config_entry.data, known_leases
            )
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CannotConnect as err:
            self._poll_failed = True
            # Keep the last known state during short outages
            if (
                self._last_success is not None
                and dt_util.utcnow() - self._last_success < self._consider_home
            ):
                _LOGGER.debug("Keeping the last known devices: %s", err)
                return self.data
            raise UpdateFailed(str(err)) from err

        if known_leases is None:
            self._leases_read = now

        connected = self.router_data.connected(self._include_lan)
        if self._poll_failed and self._last_success is not None:
            # Don't count the outage as time away, so devices can reconnect.
            # Do count one interval, or devices that left could stay home for as
            # long as polls keep failing now and then.
            outage = now - self._last_success - self.update_interval
            if outage > timedelta(0):
                self._last_seen = {
                    mac: seen + outage for mac, seen in self._last_seen.items()
                }
        self._poll_failed = False
        self._last_success = now
        self._last_seen = {
            mac: seen
            for mac, seen in self._last_seen.items()
            if now - seen < self._consider_home
        } | dict.fromkeys(connected, now)
        return set(self._last_seen)

    @callback
    def async_restore_home(self, mac: str) -> None:
        """Consider a device home, as if it was just seen."""
        if self._consider_home:
            self._last_seen.setdefault(mac, dt_util.utcnow())
            self.data.add(mac)
