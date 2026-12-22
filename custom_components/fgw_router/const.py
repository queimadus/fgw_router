"""Constants for the MEO Fiber Gateway integration."""

DOMAIN = "fgw_router"

CONF_CONSIDER_HOME = "consider_home"
CONF_DEVICE_NAMES = "device_names"
CONF_IGNORE_RANDOMIZED = "ignore_randomized"
CONF_INCLUDE_LAN = "include_lan"
CONF_TRACKED_DEVICES = "tracked_devices"

DEFAULT_HOST = "192.168.1.254"
DEFAULT_PORT = 23
DEFAULT_USERNAME = "meo"
DEFAULT_SCAN_INTERVAL = 60
DEFAULT_CONSIDER_HOME = 180

# Seconds between reads of the DHCP table, when it is used for presence
LEASES_INTERVAL = 300
