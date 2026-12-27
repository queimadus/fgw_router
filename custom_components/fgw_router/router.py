"""Telnet client for Altice/MEO Fiber Gateway routers."""

import contextlib
from dataclasses import dataclass, field, replace
import logging
import re
import telnetlib
import threading

_LOGGER = logging.getLogger(__name__)

TIMEOUT = 30
WIFI_INTERFACES = (0, 1)

_PROMPT = b"cli> "
# After the password, the router either shows its prompt or asks to log in again.
_LOGIN_RESULT = [
    re.compile(rb"cli> "),
    re.compile(rb"[\r\n]\s*Login: |Login incorrect"),
]
_MAC = r"(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}"
_DEVICES_REGEX = re.compile(rf"({_MAC})\s*\|\s*Yes", re.I)
# | Hostname | MAC Address | IPv4 Address | Expires In | Port | Active | Type |
_LEASES_REGEX = re.compile(
    rf"^\|([^|]*)\|\s*({_MAC})\s*\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|",
    re.I | re.M,
)

# Use one connection at a time. This is held by the thread that is connected, as
# that keeps running if the task that waits for it is cancelled.
_CONNECTION_LOCK = threading.Lock()


class CannotConnect(Exception):
    """The router could not be reached or gave an unexpected answer."""


class InvalidAuth(Exception):
    """The router rejected the credentials."""


@dataclass(frozen=True)
class Lease:
    """A device in the DHCP table, which also lists devices that have left."""

    name: str
    ip_address: str
    port: str
    active: bool

    @property
    def on_router_wifi(self) -> bool:
        """Return if the device is, or was last, on the router's own Wi-Fi."""
        return self.port.startswith("wl")


@dataclass(frozen=True)
class RouterData:
    """What the router knows about its devices, by lowercase MAC address."""

    wifi: set[str] = field(default_factory=set)
    leases: dict[str, Lease] = field(default_factory=dict)
    leases_complete: bool = False

    @property
    def names(self) -> dict[str, str]:
        """Return the names that devices gave to the router."""
        return {mac: lease.name for mac, lease in self.leases.items() if lease.name}

    @property
    def lan(self) -> set[str]:
        """Return the active devices that are not on the router's own Wi-Fi."""
        return {
            mac
            for mac, lease in self.leases.items()
            if lease.active and not lease.on_router_wifi
        }


def get_router_data(
    host: str, port: int, username: str, password: str, read_leases: bool
) -> RouterData:
    """Read the connected Wi-Fi clients from the router (blocking).

    Also reading the DHCP table can take the router over 10 seconds.
    """
    leases: dict[str, Lease] = {}
    leases_complete = False
    try:
        with _CONNECTION_LOCK, telnetlib.Telnet(host, port, TIMEOUT) as telnet:
            _read_until(telnet, b"Login: ")
            telnet.write(username.encode() + b"\r\n")
            _read_until(telnet, b"Password: ")
            telnet.write(password.encode() + b"\r\n")

            result, _, _ = telnet.expect(_LOGIN_RESULT, TIMEOUT)
            if result == 1:
                raise InvalidAuth("Router rejected the username or password")
            if result != 0:
                raise CannotConnect("No command prompt after logging in")

            output = ""
            for index in WIFI_INTERFACES:
                telnet.write(
                    f"wireless/show-stationinfo --wifi-index={index}\r\n".encode()
                )
                output += _read_until(telnet, _PROMPT).decode(errors="replace")
            if read_leases:
                leases, leases_complete = _read_leases(telnet)
            with contextlib.suppress(OSError):
                telnet.write(b"quit\r\n")
    except EOFError as err:
        raise CannotConnect("Router closed the connection") from err
    except OSError as err:
        raise CannotConnect(f"Connection to router failed: {err}") from err

    return RouterData(
        wifi={_normalize(mac) for mac in _DEVICES_REGEX.findall(output)},
        leases=leases,
        leases_complete=leases_complete,
    )


def _read_leases(telnet: telnetlib.Telnet) -> tuple[dict[str, Lease], bool]:
    """Return the devices in the DHCP table, and if it was read completely.

    This doesn't raise, as the Wi-Fi clients are useful without it.
    """
    try:
        telnet.write(b"lan/dhcp/show\r\n")
        output = telnet.read_until(_PROMPT, TIMEOUT)
    except (EOFError, OSError) as err:
        _LOGGER.debug("Could not read the DHCP table: %s", err)
        return {}, False
    complete = output.endswith(_PROMPT)
    if not complete:
        _LOGGER.debug("The router did not finish listing the DHCP table")

    leases = {}
    for row in _LEASES_REGEX.findall(output.decode(errors="replace")):
        name, mac, ip_address, expires, port, active, kind = map(str.strip, row)
        # A device can stay marked as active after its lease has expired. Static
        # entries, used if the router's DHCP server is off, don't have a lease.
        expired = kind.upper() == "DHCP" and expires == "0 seconds"
        lease = Lease(
            name=name,
            ip_address=ip_address,
            port=port,
            active=active.upper() == "TRUE" and not expired,
        )
        if other := leases.get(_normalize(mac)):
            # If a device is listed twice, prefer the active entry, and any name
            if other.active and not lease.active:
                lease, other = other, lease
            lease = replace(lease, name=lease.name or other.name)
        leases[_normalize(mac)] = lease
    return leases, complete


def _normalize(mac: str) -> str:
    """Return the MAC address in the format that Home Assistant uses."""
    return mac.replace("-", ":").lower()


def _read_until(telnet: telnetlib.Telnet, expected: bytes) -> bytes:
    """Read until the expected text, failing instead of returning partial data."""
    data = telnet.read_until(expected, TIMEOUT)
    if not data.endswith(expected):
        raise CannotConnect(f"Timed out waiting for {expected.decode().strip()!r}")
    return data
