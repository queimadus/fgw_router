# fgw_router
Home Assistant device_tracker implementation for Altice Fiber Gateway GR241AG

<img src="images/router.jpeg" alt="MEO Fiber Gateway router" height="300">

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
- **Device names:** each tracker gets the name that the device gave to the router, or its MAC
  address if there is none. Entity IDs are always based on the MAC address. Names are read when you
  add the router or open the options, and saved when you submit. If a device changes its name
  later, open the options and submit again. Names you set yourself in Home Assistant are kept.
- **Include wired devices and other access points:** off by default. Tick this option to also track
  devices that aren't on the router's own Wi-Fi but get their address from it by DHCP. Read the
  limitations below first.
- **Rename a device or change its icon:** open its entity's settings.
- **Change the host or credentials:** choose `Reconfigure` from the integration's menu.
- **Remove:** choose `Delete` from the integration's menu.

### Limitations

Device names, IP addresses and devices outside the router's own Wi-Fi come from the router's DHCP
table. Reading it takes the router over 10 seconds, so it is done as little as possible:

| | Option off (default) | Option on |
| --- | --- | --- |
| Devices tracked | The router's own Wi-Fi | Also wired devices, MEO extenders and other access points |
| DHCP table is read | When you add the router or open the options | Also when the integration loads, and every 5 minutes |
| Time until away | About 3 to 4 minutes, with the default settings | Can be an hour or more, for all selected devices |
| IP address attribute | No | Yes |

Leave the option off if another integration already tracks the devices on your other access points.
A person is home if any of their trackers says so, so a slow tracker here would hide that the other
integration has marked them as away. Add both trackers to the person instead.

### Upgrading from 1.x

The YAML configuration is no longer used. Remove the old configuration **before** adding the
integration in the UI. Otherwise the old entities keep their IDs and the new ones get a `_2` suffix.

1. Back up `configuration.yaml`, `secrets.yaml` and `known_devices.yaml`.
2. In `known_devices.yaml`, note the devices with `track: true`, their names and any entity IDs
   you customised.
3. Remove the `platform: fgw_router` block from `configuration.yaml`, and any `fgw_router_*`
   entries from `secrets.yaml`.
4. Delete this router's entries from `known_devices.yaml`. If nothing else uses that file, you can
   delete it.
5. Update the component, restart Home Assistant, and add the integration as described above.

New entity IDs are based on the MAC address, for example `device_tracker.ea_60_b2_1b_cd_23`.
If you had changed an entity ID in `known_devices.yaml`, change it to match in the entity's
settings, so that people and automations keep working.
