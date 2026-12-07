"""Guardrails shared by every connector. Each refusal carries a human-readable reason
that is shown in the trace, so a denied call is as visible as a successful one."""
from __future__ import annotations

import re


class Denied(Exception):
    """A guardrail refused the call. The message is shown to the user and the agent."""


PII_COLUMN = re.compile(
    r"(^|_)(phone|mobile|msisdn|email|e_mail|first_name|last_name|full_name|customer_name|"
    r"address|addr|pincode|pan|pan_number|aadhaar|aadhar|dob|date_of_birth|birth|vpa|payer_vpa|"
    r"ip|context_ip|card_number|card_isin|account_number|acc_no|ifsc|otp|password|token|secret|"
    r"lat|lng|latitude|longitude|user_agent|registration_number|reg_no|chassis|engine_number|engine_no|"
    r"policy_holder|nominee|gstin|passport|voter)(_|$)",
    re.I,
)

NOISE_DATASET = re.compile(
    r"^(beam_temp|temp_|test|z_|valkyrie_|fourier_temp|fourier_test|flux_|practice|sharding|sanpshot|"
    r"snapshot|demo_|pipeline_migration|personas_|us_ind|unomi|data_warehouse_test|finackov2_aggregated_test)"
    r"|(_test|_tmp_us|_uat|_uat_bronze|_uat_silver|_dev|_dev_web|_bkp.*|_cleaning_config|_poc)$"
    r"|^(DE_test|Analytics_de_test|DataMigrator.*|Backup|Archive|Archival|Test|TestDP|StageUat|Medallion_Test|BigQuery_Migration)$",
)

IDENT = re.compile(r"^[A-Za-z0-9_\-]+$")


def is_pii(column: str) -> bool:
    col = column.split(".")[-1].lower()
    return (col in {"name"} or bool(PII_NAME.search(col)) or bool(PII_COLUMN.search(col)) or bool(BLOB.search(col)))


# People's names (but not table_name, event_name, plan_name...).
PII_NAME = re.compile(r"(^|_)(first|last|middle|full|customer|input|user|insured|proposer|nominee|holder|owner|father|"
                      r"mother|spouse|driver|payer|account_holder|cardholder|patient|member)_?name(_|$)")
# Free-form blobs can hold anything, including personal data: never sampled.
BLOB = re.compile(r"(^|_)(meta_?data|payload|request_body|response_body|raw_?json|raw|extra_data|properties|body)$")


def is_noise_dataset(dataset: str) -> bool:
    return bool(NOISE_DATASET.search(dataset))


def dataset_layer(dataset: str) -> str:
    d = dataset.lower()
    if d.startswith("sg_") or d == "segment_silver" or d == "sg_server_events":
        return "frontend-events"
    if d.endswith("_gold") or d in {"datamart", "central_gold"} or d.startswith("datamart"):
        return "gold"
    if d.endswith("_silver") or d.endswith("flt") or d.endswith("flatten") or "flatten" in d:
        return "silver"
    if d.endswith("_bronze") or d in {"stage", "stagekafkasureos", "streamingestionprod"}:
        return "bronze"
    return "other"


LAYER_SCORE = {"silver": 3, "gold": 3, "frontend-events": 2, "bronze": 1, "other": 1}


def table_ref(ref: str, default_project: str) -> tuple[str, str, str]:
    """Validate `dataset.table` or `project.dataset.table`; returns (project, dataset, table)."""
    parts = ref.strip().strip("`").split(".")
    if len(parts) == 2:
        parts = [default_project, *parts]
    if len(parts) != 3 or not all(IDENT.match(p) for p in parts):
        raise Denied(f"'{ref}' is not a valid table reference (expected dataset.table)")
    return parts[0], parts[1], parts[2]


def safe_regex(pattern: str) -> str:
    pattern = (pattern or "").strip()
    if not pattern or len(pattern) > 200:
        raise Denied("search pattern must be 1-200 characters")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise Denied(f"invalid regex: {exc}") from exc
    return pattern.lower()


def human_bytes(n: int | float | None) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
