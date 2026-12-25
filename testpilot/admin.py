"""Provision the local staging administrator key outside the web interface."""
import argparse
import os
from pathlib import Path

from .controller import ROOT
from .store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rotate", action="store_true", help="Invalidate the previous key and issue a new one.")
    args = parser.parse_args()
    data = Path(os.environ.get("TESTPILOT_DATA", ROOT / ".testpilot"))
    try:
        key = Store(data / "testpilot.sqlite").issue_admin_key(rotate=args.rotate)
    except ValueError as error:
        parser.error(str(error))
    print("Store this key privately. It will only be shown once.")
    print(key)


if __name__ == "__main__":
    main()
