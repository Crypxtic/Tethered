import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Optional local secrets file (git-ignored): KEY=value lines, never overrides real env vars.
_envfile = ROOT / ".env"
if _envfile.exists():
    for _line in _envfile.read_text().splitlines():
        _k, _, _v = _line.partition("=")
        if _k.strip() and not _k.lstrip().startswith("#"):
            os.environ.setdefault(_k.strip(), _v.strip().strip("'\""))
DERIVED_DIR = Path(os.environ.get("CARECIRCLE_DERIVED", ROOT / "data" / "derived"))
DB_PATH = Path(os.environ.get("CARECIRCLE_DB", ROOT / "data" / "carecircle.db"))
TZ = os.environ.get("CARECIRCLE_TZ", "America/Chicago")
WEB_DIR = ROOT / "web"

# Signal engine tuning
BASELINE_DAYS = 14          # look-back window for a person's "usual"
MIN_BASELINE_DAYS = 3       # need this many prior days before judging anything
PROMPT_COOLDOWN_HOURS = 24  # a supporter gets at most one prompt per person per day
CHECKIN_QUIET_HOURS = 6     # after someone checks in, others aren't prompted for a while

# ------------------------------------------------------------------ website / accounts
PUBLIC_URL = os.environ.get("CARECIRCLE_PUBLIC_URL", "http://localhost:8000").rstrip("/")
SESSION_COOKIE = "cc_session"
# The apps' URL scheme (Android and iOS): Sensor Bio sign-in and invite links hand back to the app with it.
APP_SCHEME = os.environ.get("CARECIRCLE_APP_SCHEME", "tethered")
# Android App Links: when both are set, /.well-known/assetlinks.json lets https invite links
# (PUBLIC_URL/join/CODE) open the app directly. The fingerprint is the SHA-256 of the app's
# signing certificate (comma-separate several, e.g. debug and release).
ANDROID_PACKAGE = os.environ.get("CARECIRCLE_ANDROID_PACKAGE", "com.tethered.app")
ANDROID_CERT_SHA256 = [f.strip() for f in os.environ.get("CARECIRCLE_ANDROID_CERT_SHA256", "").split(",") if f.strip()]
# iOS universal links: "<TEAMID>.com.tethered.app". When set, /.well-known/apple-app-site-association
# lets https invite links open the iOS app directly.
IOS_APP_ID = os.environ.get("CARECIRCLE_IOS_APP_ID", "").strip()
SESSION_DAYS = 30
# How often the server re-checks everyone's band data for status changes (0 = off).
REFRESH_MINUTES = int(os.environ.get("CARECIRCLE_REFRESH_MINUTES", "30"))
# Set CARECIRCLE_SECURE_COOKIES=1 when serving over HTTPS.
SECURE_COOKIES = os.environ.get("CARECIRCLE_SECURE_COOKIES") == "1"

# ------------------------------------------------------------------ Sensor Bio
# OAuth2 app credentials from platform.sensorbio.com → Developers. Register
# `{PUBLIC_URL}/api/band/callback` as the redirect URI. Without these, users can
# still link the recorded demo band.
SENSORBIO_CLIENT_ID = os.environ.get("SENSORBIO_CLIENT_ID", "")
SENSORBIO_CLIENT_SECRET = os.environ.get("SENSORBIO_CLIENT_SECRET", "")
# Organization API key (platform.sensorbio.com → Developers). Lets the server read
# org members' data by user_id; an admin links each website account to a member.
SENSORBIO_API_KEY = os.environ.get("SENSORBIO_API_KEY", "")
# SDK Key (platform.sensorbio.com → Developer Settings). Used only server-side to mint single-use
# tokens for the Sensor Bio mobile SDK; it must never be sent to a browser or phone.
SENSORBIO_SDK_KEY = os.environ.get("SENSORBIO_SDK_KEY", "")
# Comma-separated emails of website accounts that may link org members.
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("CARECIRCLE_ADMIN_EMAILS", "").split(",") if e.strip()}
# SDK key (sbsk_...) for the Android app. The server trades it for single-use SDK tokens
# (POST /sdk/v1/token); the key itself never reaches a phone.
SENSORBIO_SDK_KEY = os.environ.get("SENSORBIO_SDK_KEY", "")
SENSORBIO_API = os.environ.get("SENSORBIO_API", "https://api.sensorbio.com")
SENSORBIO_AUTH = os.environ.get("SENSORBIO_AUTH", "https://auth.sensorbio.com")
SENSORBIO_CACHE_MINUTES = 10


def demo_mode() -> bool:
    """Demo-only conveniences: `X-User-Id` header auth and the /sim clock endpoints.
    Off unless CARECIRCLE_DEMO=1, because both let anyone act as anyone."""
    return os.environ.get("CARECIRCLE_DEMO") == "1"


def sensorbio_org_configured() -> bool:
    return bool(SENSORBIO_API_KEY)


def sensorbio_sdk_configured() -> bool:
    return bool(SENSORBIO_SDK_KEY)


def sensorbio_configured() -> bool:
    return bool(SENSORBIO_CLIENT_ID and SENSORBIO_CLIENT_SECRET)


def sensorbio_sdk_configured() -> bool:
    return bool(SENSORBIO_SDK_KEY)
