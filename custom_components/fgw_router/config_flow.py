"""Config and options flows for the MEO Fiber Gateway integration."""

from collections.abc import Mapping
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
    CONF_IGNORE_RANDOMIZED,
    CONF_TRACKED_DEVICES,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
)
from .router import CannotConnect, InvalidAuth, get_connected_devices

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
            name = device.name_by_user or device.name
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


@callback
def _options_schema(
    hass: HomeAssistant, connected: set[str], options: Mapping[str, Any]
) -> vol.Schema:
    """Return the form to select devices, filled in with the given options."""
    tracked = options.get(CONF_TRACKED_DEVICES, [])
    ignore_randomized = options.get(CONF_IGNORE_RANDOMIZED, False)
    if ignore_randomized:
        connected = {mac for mac in connected if not _is_randomized(mac)}
    names = _known_names(hass)
    choices = []
    for mac in connected.union(tracked):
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
                CONF_IGNORE_RANDOMIZED, default=ignore_randomized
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
    user_input: dict[str, Any], connected: set[str], ignored_randomized: bool
) -> dict[str, str]:
    """Normalize the MAC addresses in place, and return any form errors.

    ignored_randomized is the setting that the submitted form was shown with.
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
    if user_input[CONF_IGNORE_RANDOMIZED] != ignored_randomized and any(
        _is_randomized(mac) for mac in connected.difference(macs)
    ):
        return {"base": "list_updated"}
    return {}


class FGWConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle adding, reconfiguring and reauthenticating a router."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._connected: set[str] = set()
        self._ignored_randomized = False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "FGWOptionsFlow":
        """Return the options flow."""
        return FGWOptionsFlow()

    async def _async_try_connect(self, data: Mapping[str, Any]) -> dict[str, str]:
        """Read the devices from the router, and return any form errors."""
        try:
            self._connected = await self.hass.async_add_executor_job(
                get_connected_devices,
                data[CONF_HOST],
                data[CONF_PORT],
                data[CONF_USERNAME],
                data[CONF_PASSWORD],
            )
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
            errors = await self._async_try_connect(user_input)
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
                user_input, self._connected, self._ignored_randomized
            )
            if not errors:
                return self.async_create_entry(
                    title="MEO Fiber Gateway", data=self._data, options=user_input
                )
            self._ignored_randomized = user_input[CONF_IGNORE_RANDOMIZED]

        return self.async_show_form(
            step_id="devices",
            data_schema=_options_schema(self.hass, self._connected, user_input or {}),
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

    _ignored_randomized: bool

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        # There is no runtime data if the router was unreachable since startup
        coordinator = getattr(self.config_entry, "runtime_data", None)
        connected = coordinator.data if coordinator else set()

        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_options(user_input, connected, self._ignored_randomized)
            if not errors:
                return self.async_create_entry(data=user_input)

        options = user_input or self.config_entry.options
        self._ignored_randomized = options.get(CONF_IGNORE_RANDOMIZED, False)
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(self.hass, connected, options),
            errors=errors,
        )
