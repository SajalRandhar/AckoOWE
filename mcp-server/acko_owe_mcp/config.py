"""Environment-driven configuration for the acko-owe-data MCP server.

Every credential is read from the environment (or the deployment's secret
manager). Nothing secret is ever written to disk by this package, and no
credential value is echoed back through any tool response.

See .env.example for every supported variable and its meaning.
"""
from __future__ import annotations

import os

DEFAULT_BQ_PROJECT = "storm-wall-185017"
DEFAULT_BQ_LOCATION = "asia-south1"
# Matches the BigQuery cost guard used throughout journey discovery.
DEFAULT_MAX_BYTES = 15_000_000_000
DEFAULT_MAX_ROWS = 5_000

# Column-name tokens that must never be projected raw. Underscore segments of
# an identifier are checked too (customer_phone -> "phone"). A column only
# passes when it appears inside SHA256(...) - see guards.ensure_no_pii.
DEFAULT_PII_COLUMNS = (
    "phone,mobile,contact_number,email,email_id,pan,pan_no,pancard,pan_number,"
    "aadhaar,aadhar,aadhar_number,dob,date_of_birth,address,permanent_address,"
    "current_address,ip,ip_address,device_id,imei,whatsapp_number,gstin,"
    "passport_no,driving_license"
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}")


def _csv(name: str, default: str = "") -> tuple[str, ...]:
    raw = os.environ.get(name, default).strip()
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


class Config:
    """Runtime settings. Secrets stay in attributes and never leave via tools."""

    def __init__(self) -> None:
        self.bq_project = os.environ.get("BQ_PROJECT", DEFAULT_BQ_PROJECT).strip()
        self.bq_location = os.environ.get("BQ_LOCATION", DEFAULT_BQ_LOCATION).strip()
        self.bq_max_bytes = _env_int("BQ_MAX_BYTES_BILLED", DEFAULT_MAX_BYTES)
        self.bq_max_rows = _env_int("BQ_MAX_ROWS", DEFAULT_MAX_ROWS)
        self.bq_dataset_allowlist = _csv("BQ_DATASET_ALLOWLIST")
        self.pii_columns = frozenset(
            item.strip().lower()
            for item in os.environ.get("BQ_PII_COLUMN_BLOCKLIST", DEFAULT_PII_COLUMNS).split(",")
            if item.strip()
        )
        self.github_token = os.environ.get("GITHUB_TOKEN", "").strip()
        self.github_repo_allowlist = _csv("GITHUB_REPO_ALLOWLIST")
        # Optional per-run salt for pseudonymous per-case files. When set, it is
        # bound server-side as the @case_salt query parameter, so it never
        # enters agent context, prompts, or artifacts.
        self.case_salt = os.environ.get("CASE_SALT", "").strip()
        self.transport = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
        self.host = os.environ.get("MCP_HOST", "0.0.0.0").strip()
        self.port = _env_int("MCP_PORT", 8080)
        self.auth_token = os.environ.get("MCP_AUTH_TOKEN", "").strip()
        self.validator_path = os.environ.get("VALIDATOR_PATH", "").strip()

    def dataset_allowed(self, dataset: str) -> bool:
        """True if `dataset` is allowed under the (optional) dataset allowlist."""
        if not self.bq_dataset_allowlist:
            return True
        entries = {entry.lower() for entry in self.bq_dataset_allowlist}
        ds = dataset.lower()
        return any(entry == ds or entry.endswith("." + ds) for entry in entries)

    # Public summary for the server_info tool / smoke test - no secrets.
    def summary(self) -> dict:
        return {
            "bq_project": self.bq_project,
            "bq_location": self.bq_location,
            "bq_max_bytes_billed": self.bq_max_bytes,
            "bq_max_rows": self.bq_max_rows,
            "bq_dataset_allowlist": list(self.bq_dataset_allowlist) or "not set - all datasets reachable",
            "pii_blocklist_tokens": sorted(self.pii_columns),
            "github_auth": bool(self.github_token),
            "github_repo_allowlist": list(self.github_repo_allowlist) or "not set - token scope governs",
            "case_salt_bound": bool(self.case_salt),
            "transport": self.transport,
            "note": "observed percentiles are descriptive statistics, not SLAs; "
                    "cite job_id as evidence; n=0 means no evidence, never zero duration",
        }
