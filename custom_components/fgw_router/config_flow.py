"""Config and options flows for the MEO Fiber Gateway integration."""

import asyncio
from collections.abc import Mapping
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_CONSIDER_HOME,
    CONF_DEVICE_NAMES,
    CONF_IGNORE_RANDOMIZED,
    CONF_INCLUDE_LAN,
    CONF_TRACKED_DEVICES,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
)
from .coordinator import async_read_router
from .router import CannotConnect, InvalidAuth, RouterData

_LOGGER = logging.getLogger(__name__)

_MAC_REGEX = re.compile(r"([0-9a-f]{2}:){5}[0-9a-f]{2}")

_CREDENTIALS = {
    vol.Required(CONF_USERNAME, default=DEFAULT_USERNAME): cv.string,
    vol.Required(CONF_PASSWORD): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD)
    ),
}
CREDENTIALS_SCHEMA = vol.Schema(_CREDENTIALS)
CONNECTION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default=DEFAULT_HOST): cv.string,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
        **_CREDENTIALS,
    }
)


def _seconds(minimum: int) -> vol.All:
    """Return a field for a number of seconds."""
    return vol.All(
        NumberSelector(
            NumberSelectorConfig(
                min=minimum,
                max=3600,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="s",
            )
        ),
        vol.Coerce(int),
    )


@callback
def _known_names(hass: HomeAssistant) -> dict[str, str]:
    """Return the names Home Assistant already has for MAC addresses."""
    names: dict[str, str] = {}
    device_registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries():
        for device in dr.async_entries_for_config_entry(
            device_registry, entry.entry_id
        ):
            name = device.name_by_user
            if entry.domain != DOMAIN:
                name = name or device.name
            for kind, value in device.connections:
                mac = dr.format_mac(value)
                # Skip devices that are merely named after their MAC address
                if (
                    kind == dr.CONNECTION_NETWORK_MAC
                    and name
                    and dr.format_mac(name) != mac
                ):
                    names[mac] = name
    for entity in er.async_get(hass).entities.values():
        if entity.platform == DOMAIN and entity.name:
            names[entity.unique_id] = entity.name
    return names


def _is_randomized(mac: str) -> bool:
    """Return if the address is locally administered, as randomized ones are."""
    return bool(int(mac[:2], 16) & 0b10)


def _log_if_incomplete(router_data: RouterData) -> None:
    """Log that names may be missing, as the forms can be used without them."""
    if not router_data.leases_complete:
        _LOGGER.warning("Could not read all device names from the router")


def _selectable(router_data: RouterData, options: Mapping[str, Any]) -> set[str]:
    """Return the devices to list with the given options."""
    # The Wi-Fi client list briefly omits some devices, so use both sources
    macs = router_data.wifi | {
        mac
        for mac, lease in router_data.leases.items()
        if lease.active and lease.on_router_wifi
    }
    if options.get(CONF_INCLUDE_LAN, False):
        macs |= router_data.lan
    if options.get(CONF_IGNORE_RANDOMIZED, False):
        return {mac for mac in macs if not _is_randomized(mac)}
    return macs


def _router_names(
    router_data: RouterData, options: Mapping[str, Any]
) -> dict[str, str]:
    """Return the names given to the router, now or when last saved."""
    return options.get(CONF_DEVICE_NAMES, {}) | router_data.names


def _add_names(
    user_input: dict[str, Any], router_data: RouterData, previous: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the options to save, with the names of the selected devices."""
    names = _router_names(router_data, previous)
    return user_input | {
        CONF_DEVICE_NAMES: {
            mac: names[mac] for mac in user_input[CONF_TRACKED_DEVICES] if mac in names
        }
    }


@callback
def _options_schema(
    hass: HomeAssistant, router_data: RouterData, options: Mapping[str, Any]
) -> vol.Schema:
    """Return the form to select devices, filled in with the given options."""
    tracked = options.get(CONF_TRACKED_DEVICES, [])
    names = _router_names(router_data, options) | _known_names(hass)
    choices = []
    for mac in _selectable(router_data, options).union(tracked):
        name = names.get(mac, mac)
        label = mac.upper() if name.lower() == mac else f"{name} ({mac.upper()})"
        choices.append(SelectOptionDict(value=mac, label=label))
    choices.sort(key=lambda choice: choice["label"].lower())

    return vol.Schema(
        {
            vol.Required(CONF_TRACKED_DEVICES, default=tracked): SelectSelector(
                SelectSelectorConfig(
                    options=choices,
                    multiple=True,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_IGNORE_RANDOMIZED,
                default=options.get(CONF_IGNORE_RANDOMIZED, False),
            ): BooleanSelector(),
            vol.Required(
                CONF_INCLUDE_LAN, default=options.get(CONF_INCLUDE_LAN, False)
            ): BooleanSelector(),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): _seconds(10),
            vol.Required(
                CONF_CONSIDER_HOME,
                default=options.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME),
            ): _seconds(0),
        }
    )


def _validate_options(
    user_input: dict[str, Any], router_data: RouterData, shown: Mapping[str, Any]
) -> dict[str, str]:
    """Normalize the MAC addresses in place, and return any form errors.

    shown is the options that the submitted form was shown with.
    """
    # dict.fromkeys removes duplicates while keeping the order
    macs = list(
        dict.fromkeys(
            dr.format_mac(mac.strip()) for mac in user_input[CONF_TRACKED_DEVICES]
        )
    )
    user_input[CONF_TRACKED_DEVICES] = macs
    if not all(_MAC_REGEX.fullmatch(mac) for mac in macs):
        return {CONF_TRACKED_DEVICES: "invalid_mac"}
    # The form can't update while it is open, so show it again with the new list
    changed = _selectable(router_data, user_input) ^ _selectable(router_data, shown)
    if changed.difference(macs):
        return {"base": "list_updated"}
    return {}


class FGWConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle adding, reconfiguring and reauthenticating a router."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._router_data = RouterData()
        self._shown_options: Mapping[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "FGWOptionsFlow":
        """Return the options flow."""
        return FGWOptionsFlow()

    async def _async_try_connect(
        self, data: Mapping[str, Any], *, read_leases: bool = False
    ) -> dict[str, str]:
        """Read the devices from the router, and return any form errors."""
        try:
            self._router_data = await async_read_router(
                self.hass, data, read_leases=read_leases
            )
            if read_leases:
                _log_if_incomplete(self._router_data)
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except CannotConnect:
            return {"base": "cannot_connect"}
        return {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the connection details."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            errors = await self._async_try_connect(user_input, read_leases=True)
            if not errors:
                self._data = user_input
                return await self.async_step_devices()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                CONNECTION_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which devices to track."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_options(
                user_input, self._router_data, self._shown_options
            )
            if not errors:
                return self.async_create_entry(
                    title="MEO Fiber Gateway",
                    data=self._data,
                    options=_add_names(user_input, self._router_data, {}),
                )
            self._shown_options = user_input

        return self.async_show_form(
            step_id="devices",
            data_schema=_options_schema(
                self.hass, self._router_data, self._shown_options
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the connection details of an existing router."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            errors = await self._async_try_connect(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=user_input)

        suggested = user_input or {
            key: value for key, value in entry.data.items() if key != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                CONNECTION_SCHEMA, suggested
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start when the router rejects the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_try_connect({**entry.data, **user_input})
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA,
                user_input or {CONF_USERNAME: entry.data[CONF_USERNAME]},
            ),
            errors=errors,
        )


class FGWOptionsFlow(OptionsFlowWithReload):
    """Handle changing the tracked devices and polling settings."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._router_data = RouterData()
        self._read_task: asyncio.Task[None] | None = None
        self._read_errors: dict[str, str] = {}
        self._shown_options: Mapping[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show a message while reading the router, as that takes a while."""
        if self._read_task is None:
            self._read_task = self.hass.async_create_task(self._async_read_router())
        if not self._read_task.done():
            return self.async_show_progress(
                step_id="init",
                progress_action="read_router",
                progress_task=self._read_task,
            )
        return self.async_show_progress_done(next_step_id="devices")

    async def _async_read_router(self) -> None:
        """Read the devices and their names from the router."""
        try:
            self._router_data = await async_read_router(
                self.hass, self.config_entry.data, read_leases=True
            )
            _log_if_incomplete(self._router_data)
        except (CannotConnect, InvalidAuth):
            # Settings can still be changed, and devices typed in or removed
            self._read_errors = {"base": "cannot_connect"}

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which devices to track."""
        options = self.config_entry.options
        if user_input is None:
            errors = self._read_errors
            self._shown_options = options
        else:
            errors = _validate_options(
                user_input, self._router_data, self._shown_options
            )
            if not errors:
                return self.async_create_entry(
                    data=_add_names(user_input, self._router_data, options)
                )
            self._shown_options = user_input | {
                CONF_DEVICE_NAMES: options.get(CONF_DEVICE_NAMES, {})
            }

        return self.async_show_form(
            step_id="devices",
            data_schema=_options_schema(
                self.hass, self._router_data, self._shown_options
            ),
            errors=errors,
        )
