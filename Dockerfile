FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers TESTPILOT_DATA=/data
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 ffmpeg ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    useradd -m -u 10001 pilot && install -d -o pilot -g pilot /data
RUN pip install --no-cache-dir --no-compile playwright==1.66.0
RUN python -m playwright install --with-deps chromium --only-shell && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --no-compile -r requirements.txt playwright==1.66.0 nicegui==3.19.0
COPY testpilot/ testpilot/
USER pilot
CMD ["python", "-m", "testpilot.ui"]

FROM runtime AS resolver
USER root
RUN pip install --no-cache-dir dnslib==0.9.26
USER pilot
CMD ["python", "-m", "testpilot.cloud_dns"]

FROM runtime AS verification
COPY tests/ tests/
COPY pytest.ini .
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM runtime AS production

FROM resolver AS railway
USER root
COPY --from=caddy:2-alpine /usr/bin/caddy /usr/bin/caddy
COPY deploy/Railway.Caddyfile /app/Railway.Caddyfile
CMD ["python", "-m", "testpilot.railway"]
