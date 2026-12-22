"""Device tracker for Wi-Fi clients of the MEO Fiber Gateway."""

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.const import STATE_HOME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TRACKED_DEVICES
from .coordinator import FGWConfigEntry, FGWCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FGWConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create a tracker per selected device and remove the deselected ones."""
    tracked = entry.options.get(CONF_TRACKED_DEVICES, [])

    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id not in tracked:
            registry.async_remove(entity.entity_id)

    async_add_entities(FGWDevice(entry.runtime_data, mac) for mac in tracked)


class FGWDevice(CoordinatorEntity[FGWCoordinator], RestoreEntity, ScannerEntity):
    """A Wi-Fi client of the router. Its MAC address is also its unique ID."""

    def __init__(self, coordinator: FGWCoordinator, mac: str) -> None:
        """Initialize the tracked device."""
        super().__init__(coordinator)
        self._attr_mac_address = mac
        self._attr_name = mac.upper()

    async def async_added_to_hass(self) -> None:
        """Give devices that were home a new consider home period."""
        await super().async_added_to_hass()
        state = await self.async_get_last_state()
        if state and state.state == STATE_HOME:
            self.coordinator.async_restore_home(self.mac_address)

    @property
    def is_connected(self) -> bool:
        """Return true if the device is considered home."""
        return self.mac_address in self.coordinator.data

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Enable by default, as the user explicitly selected this device."""
        return True
