"""Network policy for the single-operator Compose installation."""
import os
from ipaddress import ip_address, ip_network

from .model import origin


def public_address(value):
    address = ip_address(value)
    if address.version == 6 and (address not in ip_network("2000::/3") or address.sixtofour or address.teredo):
        return False
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and str(address) != "168.63.129.16")


def validate_target(url):
    scheme, host, port = origin(url)
    if (scheme, host, port) == ("http", "127.0.0.1", int(os.getenv("TESTPILOT_DEMO_PORT", "8081"))):
        return
    try:
        address = ip_address(host)
    except ValueError:
        name = host.rstrip(".")
        if "." in name and not name.endswith((".localhost", ".local", ".internal")):
            return  # The container resolver checks every answer, including subsequent lookups.
    else:
        if public_address(address):
            return
    raise ValueError("Cloud testing requires a public website or the built-in fixture.")
