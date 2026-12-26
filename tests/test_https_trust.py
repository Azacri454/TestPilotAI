"""Local TLS verification through the real Playwright interception path."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import ssl
import subprocess
import threading

import pytest

from testpilot.model import Config
from testpilot.store import Store
from testpilot.worker import run_worker


def test_https_trust(tmp_path, monkeypatch):
    openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    if not Path(openssl).is_file():
        pytest.skip("OpenSSL is required for disposable certificates")
    cnf = tmp_path / "openssl.cnf"
    cnf.write_text("[req]\ndistinguished_name=dn\n[dn]\n")
    cert, key = tmp_path / "server.pem", tmp_path / "key.pem"
    subprocess.run([openssl, "req", "-config", str(cnf), "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    hits = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<main>Secure test</main>")

    store = Store(tmp_path / "state.sqlite")
    monkeypatch.delenv("NODE_EXTRA_CA_CERTS", raising=False)
    monkeypatch.delenv("NODE_USE_SYSTEM_CA", raising=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = Config(url=f"https://127.0.0.1:{server.server_port}/", recording=False)
            for trusted in (False, True):
                if trusted:
                    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(cert))
                run = store.create(cfg.model_dump(mode="json"))
                asyncio.run(run_worker(store.path, tmp_path / run, run))
                events = store.events(run)
                result, = [e["data"] for e in events if e["kind"] == "result"]
                assert not any(e["kind"] == "bug" for e in events)
                if trusted:
                    assert hits == ["/"] and result["passed"] is True
                else:
                    assert not hits and result["passed"] is None
                    assert "HTTPS certificate verification failed" in result["actual"]
                    assert not result.get("screenshot")
        finally:
            server.shutdown()
            thread.join()

