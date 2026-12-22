"""Telnet client for Altice/MEO Fiber Gateway routers."""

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
_DEVICES_REGEX = re.compile(r"((?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2})\s*\|\s*Yes", re.I)


class CannotConnect(Exception):
    """The router could not be reached or gave an unexpected answer."""


class InvalidAuth(Exception):
    """The router rejected the credentials."""


def get_connected_devices(
    host: str, port: int, username: str, password: str
) -> set[str]:
    """Return the MAC addresses of the connected Wi-Fi clients (blocking)."""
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

            output = ""
            for index in WIFI_INTERFACES:
                telnet.write(
                    f"wireless/show-stationinfo --wifi-index={index}\r\n".encode()
                )
                output += _read_until(telnet, _PROMPT).decode(errors="replace")
            telnet.write(b"quit\r\n")
    except EOFError as err:
        raise CannotConnect("Router closed the connection") from err
    except OSError as err:
        raise CannotConnect(f"Connection to router failed: {err}") from err

    return {mac.replace("-", ":").lower() for mac in _DEVICES_REGEX.findall(output)}


def _read_until(telnet: telnetlib.Telnet, expected: bytes) -> bytes:
    """Read until the expected text, failing instead of returning partial data."""
    data = telnet.read_until(expected, TIMEOUT)
    if not data.endswith(expected):
        raise CannotConnect(f"Timed out waiting for {expected.decode().strip()!r}")
    return data
