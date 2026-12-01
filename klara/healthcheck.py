"""Docker HEALTHCHECK: `python -m klara.healthcheck` -> exit 0 if /health is not failed."""

import os
import sys
import urllib.request

addr = os.getenv("HEALTH_ADDR", "127.0.0.1:8081").replace("0.0.0.0", "127.0.0.1")

try:
    with urllib.request.urlopen(f"http://{addr}/health", timeout=4) as resp:
        sys.exit(0 if resp.status == 200 else 1)
except Exception:  # noqa: BLE001 - any failure is an unhealthy container
    sys.exit(1)
