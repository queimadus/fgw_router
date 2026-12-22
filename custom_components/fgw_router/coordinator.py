"""Data update coordinator for the MEO Fiber Gateway integration."""

from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME, DEFAULT_SCAN_INTERVAL
from .router import CannotConnect, InvalidAuth, get_connected_devices

_LOGGER = logging.getLogger(__name__)

type FGWConfigEntry = ConfigEntry[FGWCoordinator]


class FGWCoordinator(DataUpdateCoordinator[set[str]]):
    """Poll the router. The data is the set of MAC addresses considered home."""

    config_entry: FGWConfigEntry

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
        self._last_seen: dict[str, datetime] = {}

    async def _async_update_data(self) -> set[str]:
        """Fetch the connected devices from the router."""
        data = self.config_entry.data
        try:
            connected = await self.hass.async_add_executor_job(
                get_connected_devices,
                data[CONF_HOST],
                data[CONF_PORT],
                data[CONF_USERNAME],
                data[CONF_PASSWORD],
            )
        except InvalidAuth as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CannotConnect as err:
            raise UpdateFailed(str(err)) from err

        now = dt_util.utcnow()
        self._last_seen = {
            mac: seen
            for mac, seen in self._last_seen.items()
            if now - seen < self._consider_home
        } | dict.fromkeys(connected, now)
        return set(self._last_seen)
