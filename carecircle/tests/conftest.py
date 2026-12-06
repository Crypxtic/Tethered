import os

# Tests drive the circle API with the demo X-User-Id header and the sim clock.
os.environ.setdefault("CARECIRCLE_DEMO", "1")
os.environ.setdefault("CARECIRCLE_REFRESH_MINUTES", "0")
# Keep a developer's local .env (real API keys) out of the tests.
for _k in ("SENSORBIO_API_KEY", "SENSORBIO_CLIENT_ID", "SENSORBIO_CLIENT_SECRET", "SENSORBIO_SDK_KEY"):
    os.environ.setdefault(_k, "")
