# Test image: the exact Home Assistant release + its matching official test harness.
# Keep HA_VERSION and requirements_test.txt in step (scripts/sync_hacs_package.sh checks).
ARG HA_VERSION=2026.12.2
FROM ghcr.io/home-assistant/home-assistant:${HA_VERSION}
COPY requirements_test.txt /tmp/requirements_test.txt
RUN pip install --no-cache-dir -r /tmp/requirements_test.txt
# No root-owned __pycache__ folders in the mounted source
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT ["python3", "-m", "pytest", "-p", "no:cacheprovider"]
