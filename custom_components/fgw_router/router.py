"""Telnet client for Altice/MEO Fiber Gateway routers."""

import contextlib
from dataclasses import dataclass, field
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
_NAMES_REGEX = re.compile(rf"^\|([^|]*)\|\s*({_MAC})\s*\|", re.I | re.M)

# Use one connection at a time. This is held by the thread that is connected, as
# that keeps running if the task that waits for it is cancelled.
_CONNECTION_LOCK = threading.Lock()


class CannotConnect(Exception):
    """The router could not be reached or gave an unexpected answer."""


class InvalidAuth(Exception):
    """The router rejected the credentials."""


@dataclass(frozen=True)
class RouterData:
    """What the router knows about its devices, by lowercase MAC address."""

    wifi: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)


def get_router_data(
    host: str, port: int, username: str, password: str, read_names: bool
) -> RouterData:
    """Read the connected Wi-Fi clients from the router (blocking).

    Also reading the names of the devices takes the router over 10 seconds.
    """
    names: dict[str, str] = {}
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
            if read_names:
                names = _read_names(telnet)
            with contextlib.suppress(OSError):
                telnet.write(b"quit\r\n")
    except EOFError as err:
        raise CannotConnect("Router closed the connection") from err
    except OSError as err:
        raise CannotConnect(f"Connection to router failed: {err}") from err

    return RouterData(
        wifi={_normalize(mac) for mac in _DEVICES_REGEX.findall(output)}, names=names
    )


def _read_names(telnet: telnetlib.Telnet) -> dict[str, str]:
    """Return the names in the DHCP table, or those read before it failed.

    The names are optional, so problems are only logged.
    """
    try:
        telnet.write(b"lan/dhcp/show\r\n")
        output = telnet.read_until(_PROMPT, TIMEOUT)
    except (EOFError, OSError) as err:
        _LOGGER.warning("Could not read the device names from the router: %s", err)
        return {}
    if not output.endswith(_PROMPT):
        _LOGGER.warning("The router did not finish listing the device names")
    return {
        _normalize(mac): name.strip()
        for name, mac in _NAMES_REGEX.findall(output.decode(errors="replace"))
        if name.strip()
    }


def _normalize(mac: str) -> str:
    """Return the MAC address in the format that Home Assistant uses."""
    return mac.replace("-", ":").lower()


def _read_until(telnet: telnetlib.Telnet, expected: bytes) -> bytes:
    """Read until the expected text, failing instead of returning partial data."""
    data = telnet.read_until(expected, TIMEOUT)
    if not data.endswith(expected):
        raise CannotConnect(f"Timed out waiting for {expected.decode().strip()!r}")
    return data
