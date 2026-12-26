import secrets

import pytest
from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from testpilot.jury_auth import Guard
from testpilot.planner import ollama_url


@pytest.mark.parametrize("url", [
    "http://localhost:11434/api/generate", "http://127.0.0.1:11434@evil.test/api/generate",
    "https://192.168.1.1/api/generate", "http://127.0.0.1:65536/api/generate",
])
def test_local_model_only(url, monkeypatch):
    monkeypatch.setenv("TESTPILOT_OLLAMA_URL", url)
    with pytest.raises(ValueError):
        ollama_url()


def test_guard(tmp_path):
    password = secrets.token_hex(16)
    host = tmp_path / "public-host"
    domain = "test.trycloudflare.com"
    origin = "https://" + domain
    guard = Guard(PlainTextResponse("private"), password, "127.0.0.1:18129", host)
    client = TestClient(guard, base_url=origin, follow_redirects=False)
    client.headers.update({"origin": origin, "x-forwarded-proto": "https"})
    assert client.get("/login").status_code == 403
    host.write_text(domain)
    assert client.get("/login").status_code == 200
    for path in ("/admin", "/evidence/case-1.png", "/evidence/report.html", "/_nicegui_ws/socket.io/"):
        assert client.get(path).status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("wss://" + domain + "/_nicegui_ws/socket.io/"):
            pytest.fail("Anonymous WebSocket accepted")
    response = client.post("/login", data={"password": password})
    assert response.status_code == 303
    assert all(word in response.headers["set-cookie"] for word in ["Secure", "HttpOnly", "SameSite=strict"])
    assert client.get("/").text == "private"
    assert client.get("/", headers={"origin": "https://other.test"}).status_code == 403
    assert client.get("/", headers={"x-forwarded-proto": "http"}).status_code == 403
    assert client.get("/", headers={"host": "127.0.0.1:18129"}).status_code == 403
    assert client.post("/admin").status_code == 403
    for _ in range(7):
        assert client.post("/login", data={"password": "wrong"}).status_code == 401
    assert client.post("/login", data={"password": password}).status_code == 429
    guard.sessions.clear()
    assert client.get("/evidence/report.json").status_code == 401


def test_direct_dashboard(tmp_path):
    host = tmp_path / "public-host"
    host.write_text("demo.trycloudflare.com")
    guard = Guard(PlainTextResponse("dashboard"), secrets.token_hex(16), "127.0.0.1:18131", host, direct=True)
    client = TestClient(guard, base_url="https://demo.trycloudflare.com", follow_redirects=False)
    client.headers["x-forwarded-proto"] = "https"
    assert client.get("/login").status_code == 404
    assert client.get("/evidence/test/report.html").status_code == 401
    dashboard = client.get("/")
    assert dashboard.status_code == 200 and dashboard.text == "dashboard"
    assert "Secure" in dashboard.headers["set-cookie"]
    assert client.get("/asset").status_code == 200
    assert client.get("/", headers={"origin": "https://other.test"}).status_code == 403
