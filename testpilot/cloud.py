"""Streamlit-specific runtime configuration."""
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

import streamlit as st


def setting(key):
    if key in os.environ:
        return os.environ[key].strip()
    try:
        return str(st.secrets.get(key, "")).strip()
    except FileNotFoundError:
        return ""


def public_url(value):
    if not value:
        return ""
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.query or url.fragment or "\\" in value):
        raise ValueError("Use a plain HTTPS URL without credentials or query parameters.")
    return value


@st.cache_resource
def prepare_browser():
    if sys.platform == "win32" and not os.getenv("TESTPILOT_CHROMIUM"):
        bundled = Path(__file__).resolve().parents[1] / ".browsers"
        shell = next(bundled.glob("chromium_headless_shell-*/*/chrome-headless-shell.exe"), None)
        if shell:
            os.environ["TESTPILOT_CHROMIUM"] = str(shell)
    if sys.platform != "linux" or not shutil.which("chromium"):
        return
    import playwright
    os.environ["TESTPILOT_CHROMIUM"] = shutil.which("chromium")
    # Playwright locates its video encoder by revision, even with a custom browser.
    if shutil.which("ffmpeg") and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        registry = Path(playwright.__file__).parent / "driver/package/browsers.json"
        browsers = json.loads(registry.read_text())["browsers"]
        revision = next(b["revision"] for b in browsers if b["name"] == "ffmpeg")
        root = Path.home() / ".cache/testpilot"
        encoder = root / f"ffmpeg-{revision}" / "ffmpeg-linux"
        encoder.parent.mkdir(parents=True, exist_ok=True)
        if not encoder.exists():
            encoder.symlink_to(shutil.which("ffmpeg"))
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(root)
