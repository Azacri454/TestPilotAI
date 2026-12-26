import pytest

from testpilot.cloud import public_address, validate_target


@pytest.mark.parametrize("address", [
    "0.0.0.0", "127.0.0.1", "169.254.169.254", "168.63.129.16", "10.0.0.1",
    "172.17.0.1", "192.168.1.1", "100.64.0.1", "224.0.0.1", "::1", "fc00::1",
    "::ffff:7f00:1", "64:ff9b::7f00:1", "2002:7f00:1::",
])
def test_cloud_private_addresses(address):
    assert not public_address(address)
    host = f"[{address}]" if ":" in address else address
    with pytest.raises(ValueError):
        validate_target(f"http://{host}/")


def test_cloud_targets(monkeypatch):
    monkeypatch.delenv("TESTPILOT_DEMO_PORT", raising=False)
    for host in ("localhost", "foo.localhost", "host.docker.internal", "ollama",
                 "127.0.0.1:11434", "127.0.0.1:8080", "2130706433"):
        with pytest.raises(ValueError):
            validate_target(f"http://{host}/")
    validate_target("http://127.0.0.1:8081/")
    validate_target("https://www.example.org/")
    assert public_address("1.1.1.1")
