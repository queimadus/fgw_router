# fgw_router
Home Assistant device_tracker implementation for Altice Fiber Gateway GR241AG

![router](https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQbkuz3EpT-XWHLZlPKgxVSAcrZgd8pn8j7yg&usqp=CAU)

### Installation
It's recommended to install this via [HACS](https://github.com/custom-components/hacs).
It isn't part of the defaults but you can add it by going to:

`HACS > Integrations > Custom repositories (on the top-right corner 3 dots)`

and adding:

Repository:<br/>
`queimadus/fgw_router`<br/>
Category:<br/>
`Integration`

Restart Home Assistant after installing. Requires Home Assistant 2025.8 or newer.

### Configuration

Everything is managed from the Home Assistant UI, in `Settings > Devices & services`.

- **Add the router:** choose `Add integration`, search for `MEO Fiber Gateway`, and enter the
  connection details. Telnet must be enabled on the router. The default username and password
  are both `meo`.
- **Choose devices:** select which of the connected devices to track, or type the MAC address of
  a device that is offline. To change the selection, the update interval or the time before a
  device is marked as away, open the integration's options (`Configure` or the cog icon).
- **Ignore randomized hardware addresses:** tick this option to leave randomized (private) MAC
  addresses out of the device list. Many phones use one by default. To track such a phone by its
  real address, turn off the private or randomized address for your Wi-Fi network on the phone.
  Devices you already selected are kept.
- **Rename a device or change its icon:** open its entity's settings.
- **Change the host or credentials:** choose `Reconfigure` from the integration's menu.
- **Remove:** choose `Delete` from the integration's menu.

### Upgrading from 1.x

The YAML configuration is no longer used. To keep the same entity IDs, clean up **before** adding
the integration in the UI:

1. Note which devices have `track: true` in `known_devices.yaml`, and their names.
2. Remove the `platform: fgw_router` block from `configuration.yaml`, and the
   `fgw_router_*` entries from `secrets.yaml`.
3. Remove this router's devices from `known_devices.yaml`.
4. Update the component, restart Home Assistant, and add the integration as described above.

New entities are named after the MAC address, for example `device_tracker.ea_60_b2_1b_cd_23`.
If you had changed an entity ID in `known_devices.yaml`, change it to match in the entity's
settings, so that people and automations keep working.
