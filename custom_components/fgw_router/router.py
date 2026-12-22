"""Telnet client for Altice/MEO Fiber Gateway routers."""

from dataclasses import dataclass
import re
import telnetlib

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
    rf"^\|([^|]*)\|\s*({_MAC})\s*\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|", re.I | re.M
)


class CannotConnect(Exception):
    """The router could not be reached or gave an unexpected answer."""


class InvalidAuth(Exception):
    """The router rejected the credentials."""


@dataclass(frozen=True)
class Lease:
    """A device in the DHCP table, which includes devices that have left."""

    hostname: str
    ip_address: str
    port: str
    active: bool


@dataclass(frozen=True)
class RouterData:
    """What the router knows about its devices, by lowercase MAC address."""

    wifi: set[str]
    leases: dict[str, Lease]

    def connected(self, include_lan: bool) -> set[str]:
        """Return the Wi-Fi clients and, optionally, all other active devices."""
        if not include_lan:
            return self.wifi
        return self.wifi | {mac for mac, lease in self.leases.items() if lease.active}

    def selectable(self, include_lan: bool) -> set[str]:
        """Return the devices to choose from.

        The Wi-Fi client list briefly omits some connected devices, so add the
        ones that are active on a Wi-Fi port according to the DHCP table.
        """
        return self.connected(include_lan) | {
            mac
            for mac, lease in self.leases.items()
            if lease.active and lease.port.startswith("wl")
        }


def get_router_data(
    host: str,
    port: int,
    username: str,
    password: str,
    known_leases: dict[str, Lease] | None = None,
) -> RouterData:
    """Read the Wi-Fi clients and the DHCP table from the router (blocking).

    Reading the DHCP table takes the router over 10 seconds, so it is skipped
    if known_leases is given.
    """
    try:
        with telnetlib.Telnet(host, port, TIMEOUT) as telnet:
            _read_until(telnet, b"Login: ")
            telnet.write(username.encode() + b"\r\n")
            _read_until(telnet, b"Password: ")
            telnet.write(password.encode() + b"\r\n")

            result, _, _ = telnet.expect(_LOGIN_RESULT, TIMEOUT)
            if result == 1:
                raise InvalidAuth("Router rejected the username or password")
            if result != 0:
                raise CannotConnect("No command prompt after logging in")

            stations = "".join(
                _run(telnet, f"wireless/show-stationinfo --wifi-index={index}")
                for index in WIFI_INTERFACES
            )
            if known_leases is None:
                leases = _parse_leases(_run(telnet, "lan/dhcp/show"))
            else:
                leases = known_leases
            telnet.write(b"quit\r\n")
    except EOFError as err:
        raise CannotConnect("Router closed the connection") from err
    except OSError as err:
        raise CannotConnect(f"Connection to router failed: {err}") from err

    return RouterData(
        wifi={_normalize(mac) for mac in _DEVICES_REGEX.findall(stations)},
        leases=leases,
    )


def _normalize(mac: str) -> str:
    """Return the MAC address in the format that Home Assistant uses."""
    return mac.replace("-", ":").lower()


def _parse_leases(output: str) -> dict[str, Lease]:
    """Parse the DHCP table. Unknown output results in no leases."""
    leases = {}
    for row in _LEASES_REGEX.findall(output):
        hostname, mac, ip_address, expires, port, active = map(str.strip, row)
        leases[_normalize(mac)] = Lease(
            hostname=hostname,
            ip_address=ip_address,
            port=port,
            # A device can stay marked as active after its lease has expired
            active=active.upper() == "TRUE" and expires != "0 seconds",
        )
    return leases


def _run(telnet: telnetlib.Telnet, command: str) -> str:
    """Run a command and return its output."""
    telnet.write(command.encode() + b"\r\n")
    return _read_until(telnet, _PROMPT).decode(errors="replace")


def _read_until(telnet: telnetlib.Telnet, expected: bytes) -> bytes:
    """Read until the expected text, failing instead of returning partial data."""
    data = telnet.read_until(expected, TIMEOUT)
    if not data.endswith(expected):
        raise CannotConnect(f"Timed out waiting for {expected.decode().strip()!r}")
    return data
