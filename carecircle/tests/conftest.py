import os

# Tests drive the circle API with the demo X-User-Id header and the sim clock.
os.environ.setdefault("CARECIRCLE_DEMO", "1")
os.environ.setdefault("CARECIRCLE_REFRESH_MINUTES", "0")
