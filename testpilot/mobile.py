"""Optional private HTTPS listener exposing only the administrator review UI."""
import argparse
from ipaddress import IPv4Address, IPv4Network
import os
from pathlib import Path
import ssl

from nicegui import ui

from .approvals import dashboard
from .store import Store


def private_address(value):
    address = IPv4Address(value)
    if not any(address in IPv4Network(network) for network in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10")):
        raise ValueError("Use an explicit private network or VPN address.")
    return str(address)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=private_address, required=True)
    parser.add_argument("--cert", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    args = parser.parse_args()
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(args.cert, args.key)
    data = Path(os.environ.get("TESTPILOT_DATA", Path(__file__).resolve().parents[1] / ".testpilot"))
    store = Store(data / "testpilot.sqlite")

    @ui.page("/admin")
    def admin_page():
        dashboard(store)

    ui.run(host=args.host, port=8443, title="TestPilot approvals", reload=False, show=False,
           ssl_certfile=str(args.cert), ssl_keyfile=str(args.key))


if __name__ == "__main__":
    main()

