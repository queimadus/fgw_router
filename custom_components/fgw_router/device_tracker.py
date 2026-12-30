"""Device tracker for the devices connected to the MEO Fiber Gateway."""

from homeassistant.components.device_tracker import (
    DOMAIN as DEVICE_TRACKER_DOMAIN,
    ScannerEntity,
)
from homeassistant.const import STATE_HOME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import CONF_DEVICE_NAMES, CONF_TRACKED_DEVICES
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
    _remove_untracked_devices(hass, entry, tracked)

    names = entry.options.get(CONF_DEVICE_NAMES, {})
    async_add_entities(
        FGWDevice(entry.runtime_data, mac, names.get(mac)) for mac in tracked
    )


@callback
def _remove_untracked_devices(
    hass: HomeAssistant, entry: FGWConfigEntry, tracked: list[str]
) -> None:
    """Remove the device registry entries of deselected devices."""
    registry = dr.async_get(hass)
    connections = {(dr.CONNECTION_NETWORK_MAC, mac) for mac in tracked}
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not connections.isdisjoint(device.connections):
            continue
        if hasattr(device, "config_entry_id"):
            registry.async_remove_device(device.id)
        else:
            # Older Home Assistant versions share devices between integrations,
            # so only detach this one
            registry.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )


class FGWDevice(CoordinatorEntity[FGWCoordinator], RestoreEntity, ScannerEntity):
    """A device connected to the router. Its MAC address is also its unique ID."""

    def __init__(self, coordinator: FGWCoordinator, mac: str, name: str | None) -> None:
        """Initialize the tracked device."""
        super().__init__(coordinator)
        self._attr_mac_address = mac
        self._attr_hostname = name
        self._attr_name = name or mac.upper()
        # Base the ID on the address, as names can change or be missing
        self.entity_id = f"{DEVICE_TRACKER_DOMAIN}.{slugify(mac)}"
        self._attr_device_info = DeviceInfo(
            connections={(dr.CONNECTION_NETWORK_MAC, mac)}, name=self._attr_name
        )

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
    def ip_address(self) -> str | None:
        """Return the IP address, if the DHCP table is being read."""
        lease = self.coordinator.router_data.leases.get(self.mac_address)
        return lease.ip_address or None if lease and self.is_connected else None

    @property
    def entity_registry_enabled_default(self) -> bool:
        """Enable by default, as the user explicitly selected this device."""
        return True
