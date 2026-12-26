"""Start the existing UI, a filtering DNS listener and the authenticated Railway edge."""
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path


def main():
    port = int(os.environ["PORT"])
    if not 1024 <= port <= 65535 or port in {8081, 18082, 11434}:
        raise ValueError("Set PORT to 8080 or another unused non-privileged port")
    password_hash = os.environ.pop("OPERATOR_HASH", "")
    if not re.fullmatch(r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}", password_hash):
        raise ValueError("Set OPERATOR_HASH to a Caddy bcrypt hash")
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
    if domain and not re.fullmatch(r"[a-zA-Z0-9.-]+", domain):
        raise ValueError("Invalid public hostname")
    public = "https://" + domain if domain else f"http://localhost:{port}"
    data = Path("/data")
    os.chown(data, 10001, 10001)
    resolver = Path("/etc/resolv.conf")
    upstream = next(line.split()[1] for line in resolver.read_text().splitlines()
                    if line.startswith("nameserver "))
    if upstream == "127.0.0.1":
        upstream = (data / ".dns").read_text().strip()
    else:
        (data / ".dns").write_text(upstream)
    resolver.write_text("nameserver 127.0.0.1\noptions timeout:4 attempts:2\n")
    children = []

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        # Bind port 53 before dropping privileges in the resolver.
        children.append(subprocess.Popen([sys.executable, "-m", "testpilot.cloud_dns"],
                                         env={"DNS_UPSTREAM": upstream, "PATH": os.environ["PATH"]}))
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
        os.environ.update(HOME="/home/pilot", TESTPILOT_CLOUD="1", TESTPILOT_HOST="127.0.0.1",
                          TESTPILOT_PORT="18082", TESTPILOT_DEMO_PORT="8081",
                          TESTPILOT_DEMO_LINK=public + "/northstar", TESTPILOT_DATA="/data")
        children.append(subprocess.Popen([sys.executable, "-m", "testpilot.ui"]))
        children.append(subprocess.Popen(["caddy", "run", "--config", "/app/Railway.Caddyfile",
                                          "--adapter", "caddyfile"],
                                         env=dict(PATH=os.environ["PATH"], HOME="/home/pilot", PORT=str(port),
                                                  PUBLIC_ORIGIN=public, PUBLIC_PROTOCOL=public.split(":")[0],
                                                  OPERATOR_HASH=password_hash)))
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise SystemExit(1)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    main()
