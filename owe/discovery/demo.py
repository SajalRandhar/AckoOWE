"""Demo connectors (OWE_DEMO=1): answer the same guarded queries from fixtures modelled on
real storm-wall-185017 metadata (6 Dec 2026), and search two small bundled repos. Lets anyone try
the full flow off VPN. Every demo result is labelled "demo" in the trace."""
from __future__ import annotations

import re
from pathlib import Path

from .config import PKG
from .connectors.code import Code

TABLES = [
    ("central_kyc_prod_silver", "kyc_request_flat", 8136698), ("central_kyc_prod_silver", "kyc_request", 8136698),
    ("central_kyc_prod_silver", "kyc_history", 21000000), ("central_kyc_prod_silver", "ckyc_details", 5200000),
    ("central_kyc_prod_bronze", "kyc_request", 11416845), ("central_gold", "fact_kyc_request", 8796856),
    ("Stage", "central_kyc_prod_kyc_request", 11285103), ("DE_test", "kyc_request_copy_2dec", 11355532),
    ("payinservice_silver", "payment_flat", 64000000), ("payinservice_silver", "refund", 900000),
    ("payinservice_silver", "audit_log_flat", 220000000), ("Stage", "ackore_policy", 31000000),
    ("auto_ackore_silver", "policy", 30500000), ("mongo_sureos_silver", "communication_history", 410000000),
    ("stream_ingestion_prod_silver", "acko_central_tpd_communication_history", 980000000),
    ("sg_auto_buy_prod", "tap_btn_checkout_cta", 12707284), ("sg_auto_buy_prod", "order_confirmation_details", 10278653),
    ("sg_auto_buy_prod", "autobuy_kyc_status", 2400000), ("sg_auto_buy_prod", "error_triggered_on_cta", 29953930),
    ("sg_auto_buy_prod", "tap_btn_verify_otp", 5684430), ("sg_health_retail_acko_prod_ios", "tap_upload_kyc_document", 140000),
    ("sg_central_payment_acko_prod", "payment_initiated", 9800000), ("sg_central_payment_acko_prod", "payment_success", 8100000),
    ("sg_central_payment_acko_prod", "payment_failed", 1300000),
]
COLUMNS = {
    # real schema of central_kyc_prod_silver.kyc_request_flat (6 Dec 2026)
    "central_kyc_prod_silver.kyc_request_flat": [
        ("_link", "STRING", False), ("tenant_id", "STRING", False), ("document_group_id", "STRING", False),
        ("status", "STRING", False), ("id", "STRING", False), ("input_name", "STRING", False),
        ("config_id", "STRING", False), ("phone_hashed", "STRING", False), ("updated_on", "TIMESTAMP", True),
        ("kyc_id", "STRING", False), ("name", "STRING", False), ("created_on", "STRING", False),
        ("kyc_purpose", "STRING", False), ("meta_data", "STRING", False), ("dob", "STRING", False),
        ("user_id", "STRING", False), ("pan", "STRING", False), ("reference_id", "STRING", False),
        ("phone", "STRING", False), ("created_for", "STRING", False), ("combine_id", "STRING", False),
        ("reuse_existing_kyc", "STRING", False)],
    "payinservice_silver.payment_flat": [
        ("payment_id", "STRING", False), ("order_id", "STRING", False), ("lob", "STRING", False), ("status", "STRING", False),
        ("webhook_status", "STRING", False), ("gateway", "STRING", False), ("payment_method", "STRING", False),
        ("amount", "NUMERIC", False), ("pg_response_payer_vpa", "STRING", False), ("created_at", "TIMESTAMP", False),
        ("updated_at", "TIMESTAMP", False), ("ingested_date", "DATE", True)],
    "auto_ackore_silver.policy": [
        ("policy_id", "STRING", False), ("policy_number", "STRING", False), ("proposal_id", "STRING", False),
        ("order_id", "STRING", False), ("policy_status", "STRING", False), ("issued_on", "TIMESTAMP", False),
        ("start_date", "DATE", False), ("updated_at", "TIMESTAMP", False), ("ingested_date", "DATE", True)],
}
VALUES = {
    # real 7-day distribution on kyc_request_flat.status (6 Dec 2026)
    "kyc_request_flat.status": [("SUCCESS", 50608), ("PARTIAL_SUCCESS", 6358), ("FAILED", 4657), ("CREATED", 4461),
                                ("INITIATED", 4222), ("REJECTED", 235), ("VERIFICATION_PENDING", 2)],
    "kyc_purpose": [("PROPOSAL", 61102), ("ENDORSEMENT", 9440)],
    "status": [("CHARGED", 182330), ("PENDING_VBV", 22301), ("AUTHORIZATION_FAILED", 9120), ("AUTO_REFUNDED", 1220)],
    "webhook_status": [("SENT", 170221), ("FAILED", 3120), ("NOT_SENT", 9001)],
    "policy_status": [("ISSUED", 118220), ("PENDING_ISSUANCE", 2211), ("CANCELLED", 1802)],
}


class DemoBackend:
    name = "demo fixture"

    def run(self, kind, sql, params, *, dry_run, max_bytes):
        if dry_run:
            return {"rows": [], "bytes_processed": 180 * 1024**2}
        rows = getattr(self, f"_{kind}")(sql, params)
        billed = {"find_tables": 10485760, "find_columns": 10485760, "describe": 10485760,
                  "usage": 2006974464, "profile": 160 * 1024**2, "freshness": 90 * 1024**2}.get(kind, 0)
        return {"rows": rows, "bytes_processed": billed, "bytes_billed": billed}

    def _find_tables(self, sql, p):
        rx = re.compile(p["pat"], re.I)
        return [{"dataset": d, "table": t, "table_type": "BASE TABLE"} for d, t, _ in TABLES if rx.search(t)]

    def _find_columns(self, sql, p):
        rx = re.compile(p["pat"], re.I)
        out = []
        for ref, cols in COLUMNS.items():
            d, t = ref.split(".")
            out += [{"dataset": d, "table": t, "column": c, "data_type": ty, "is_partition": part}
                    for c, ty, part in cols if rx.search(c)]
        if rx.search("kyc_status"):
            out += [{"dataset": "sg_auto_buy_prod", "table": "autobuy_kyc_status", "column": "kyc_status",
                     "data_type": "STRING", "is_partition": False},
                    {"dataset": "retail_travel_gold", "table": "fact_retail_travel_policy", "column": "kyc_status",
                     "data_type": "STRING", "is_partition": False}]
        return out

    def _dataset_tables(self, sql, p):
        ds = re.search(r"`[^.]+\.([^.]+)\.__TABLES__`", sql).group(1)
        names = set((p.get("names") or "").split(",")) - {""}
        return [{"table": t, "row_count": n, "size_gb": round(n / 2e6, 2), "last_modified": "2026-12-06 05:40:12"}
                for d, t, n in TABLES if d == ds and (not names or t in names)]

    def _describe(self, sql, p):
        ds = re.search(r"`[^.]+\.([^.]+)\.INFORMATION_SCHEMA", sql).group(1)
        cols = COLUMNS.get(f"{ds}.{p['t']}")
        if cols is None:
            cols = [("id", "STRING", False), ("status", "STRING", False), ("created_at", "TIMESTAMP", False),
                    ("updated_at", "TIMESTAMP", False), ("_PARTITIONTIME", "TIMESTAMP", True)]
        return [{"column": c, "data_type": ty, "is_partition": part, "cluster_pos": None, "description": None}
                for c, ty, part in cols]

    def _profile(self, sql, p):
        col = re.search(r"CAST\((\w+) AS STRING\)", sql).group(1)
        table = re.search(r"\.(\w+)` ", sql + " ").group(1)
        vals = VALUES.get(f"{table}.{col}") or VALUES.get(col, [("UNKNOWN", 1)])
        return [{"value": v, "n": n} for v, n in vals]

    def _freshness(self, sql, p):
        return [{"latest": "2026-12-06 11:02:44", "rows_7d": 412330}]

    def _event_volume(self, sql, p):
        if "autobuy_kyc_status" in sql:   # real daily counts, 23 Nov - 6 Dec 2026
            real = [10772, 10182, 9910, 9747, 9160, 9884, 9091, 11307, 12406, 12099, 11840, 10916, 11286, 7054]
            return [{"day": f"2026-{'11' if i < 8 else '12'}-{(23 + i) if i < 8 else (i - 7):02d}", "events": n}
                    for i, n in enumerate(real)]
        base = 7800 if "checkout" in sql else 2100
        days = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29",
                "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]
        drop = "kyc" in sql
        return [{"day": d, "events": int(base * (0.45 if drop and i >= 11 else 1) * (0.55 if i == 13 else 1)
                                          * (1 + ((i * 7) % 5 - 2) / 40))} for i, d in enumerate(days)]

    def _usage(self, sql, p):
        return [{"table": t, "readers": 6 + i * 3, "queries": 737 - i * 120, "last_read": "2026-12-06 11:01:02"}
                for i, t in enumerate(p["tables"].split(",")[:6])]


class DemoCode(Code):
    def __init__(self):
        super().__init__()
        self.dirs = [PKG / "demo_repos"]
        self._token = ""

    def configured(self) -> dict:
        return {"local_dirs": ["demo_repos (bundled demo)"], "github": False}
