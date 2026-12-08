"""Source Discovery configuration, read from the repository `.env` (gitignored) and the environment.

Only one secret is needed for the AI path: a personal Bifrost key (`sk-bf-…`). Put it in `.env` as
OWE_BIFROST_API_KEY, or paste it once in the console (Status → Connections), which stores it in
`.owe/discovery/bifrost.key` (file mode 600, gitignored). BigQuery uses each person's own gcloud login.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("OWE_DISCOVERY_DATA") or (REPO / ".owe" / "discovery")).expanduser()


def _load_dotenv(path: Path = REPO / ".env") -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.split(" #")[0].strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key, value)


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


KEY_FILE = DATA_DIR / "bifrost.key"
EMAIL_FILE = DATA_DIR / "bifrost.email"
PREFS_FILE = DATA_DIR / "prefs.json"


def bifrost_key() -> str:
    if env("OWE_BIFROST_API_KEY"):
        return env("OWE_BIFROST_API_KEY")
    try:
        return KEY_FILE.read_text().strip()
    except FileNotFoundError:
        return ""


def bifrost_email() -> str:
    """The email that goes with the Bifrost key (sent as the request `user`). Saved from Connections, or OWE_BIFROST_EMAIL."""
    if env("OWE_BIFROST_EMAIL"):
        return env("OWE_BIFROST_EMAIL")
    try:
        return EMAIL_FILE.read_text().strip()
    except FileNotFoundError:
        return ""


def save_bifrost(key: str, email: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_text(key.strip() + "\n")
    EMAIL_FILE.write_text(email.strip() + "\n")
    os.chmod(KEY_FILE, 0o600)
    os.chmod(EMAIL_FILE, 0o600)


def _bigquery_credentials_available() -> bool:
    from .connectors.bigquery import _Token
    from .guards import Denied

    try:
        return bool(_Token.get())
    except Denied:
        return False


class Settings:
    # AI gateway: ACKO's hosted Bifrost (OpenAI-compatible; base includes the API prefix).
    bifrost_url = env("OWE_BIFROST_BASE_URL", "https://lpu-hack.ackodev.com").rstrip("/")
    bifrost_timeout = int(env("OWE_DISCOVERY_LLM_TIMEOUT", "180"))
    provider = "bifrost"
    model = env("OWE_DISCOVERY_MODEL", "")          # empty: personal default, else the first qualified model
    max_steps = int(env("OWE_DISCOVERY_MAX_STEPS", "40"))

    # BigQuery (read-only, the user's own gcloud identity)
    bq_project = env("OWE_DISCOVERY_BQ_PROJECT", "storm-wall-185017")
    bq_billing_project = env("OWE_DISCOVERY_BQ_BILLING_PROJECT") or env("OWE_DISCOVERY_BQ_PROJECT", "storm-wall-185017")
    bq_location = env("OWE_DISCOVERY_BQ_LOCATION", "asia-south1")
    vahan_upload_table = env("OWE_VAHAN_UPLOAD_TABLE")
    vahan_status_host = env("OWE_VAHAN_STATUS_HOST")
    bq_max_bytes_per_query = int(env("OWE_DISCOVERY_MAX_BYTES", str(5 * 1024**3)))
    bq_max_bytes_per_case = int(env("OWE_DISCOVERY_MAX_BYTES_PER_CASE", str(40 * 1024**3)))

    # Code
    github_org = env("OWE_DISCOVERY_GITHUB_ORG")
    github_token = env("OWE_DISCOVERY_GITHUB_TOKEN")
    code_dirs = [p for p in env("OWE_DISCOVERY_CODE_DIRS").split(":") if p]

    # Product analytics (optional; Segment-in-BigQuery works without them)
    amplitude_api_key = env("OWE_AMPLITUDE_API_KEY")
    amplitude_secret = env("OWE_AMPLITUDE_SECRET_KEY")
    amplitude_region = env("OWE_AMPLITUDE_REGION", "us")
    segment_token = env("OWE_SEGMENT_API_TOKEN")

    # auto: live BigQuery when the service account (secrets/) or your gcloud login works, otherwise labelled demo fixtures
    mode_setting = env("OWE_DISCOVERY_MODE", "auto").lower()
    _demo: bool | None = None
    _demo_retry_at = 0.0

    @property
    def demo(self) -> bool:
        if self.mode_setting == "demo":
            return True
        if self.mode_setting == "live":
            return False
        if self._demo is None or (self._demo and time.monotonic() >= self._demo_retry_at):
            self._demo = not _bigquery_credentials_available()
            self._demo_retry_at = time.monotonic() + 30
        return self._demo


settings = Settings()
