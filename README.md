# fgw_router
Home Assistant device_tracker implementation for Altice Fiber Gateway GR241AG

<img src="images/router.jpeg" alt="MEO Fiber Gateway router" height="300">

### Installation

Install it from the Home Assistant Marketplace, available since Home Assistant 2026.11:

1. Go to `Settings > Marketplace` and select `Add from link` in the top-right corner.
2. Paste `https://github.com/queimadus/fgw_router` and select `Add`. If you haven't connected the
   Marketplace to GitHub yet, it asks you to. Repositories added from a link require it.
3. Search for `fgw_router`, open it and select `Install`.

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
  Reading the names can take over 10 seconds.
- **Include wired devices and other access points:** off by default, so only devices on the router's
  own Wi-Fi are tracked. Tick this option to also track devices that are connected by cable, through
  a MEO extender or through another access point on the same network. The trackers then also show
  the IP address.
  - How soon a device on another access point shows as away also depends on that access point. It can
    take 10 minutes or more after leaving.
  - If another integration already tracks the same access points, you may not need this option. A
    person with both trackers stays home until both show the device as away.
  - The router has to run a slow command on every update for this, so increase the update interval if
    that causes problems. If you do, keep `Consider home` at least three times as long as the update
    interval. Otherwise, a failed update or two can make all trackers unavailable.
- **Rename a device or change its icon:** open its entity's settings.
- **Change the host or credentials:** choose `Reconfigure` from the integration's menu.
- **Remove:** choose `Delete` from the integration's menu.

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
