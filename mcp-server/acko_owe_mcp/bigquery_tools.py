"""Guarded, read-only BigQuery tools for journey discovery.

Every query goes through guards.ensure_single_select / ensure_no_pii /
ensure_datasets, is dry-runned against the byte budget, and executes with
maximum_bytes_billed set. The job_id and console URL are returned so agents
can cite them as evidence - the same discipline as the motor/health maps.
"""
from __future__ import annotations

import base64
import datetime
import decimal
from typing import Any

from .config import Config
from .guards import GuardError, ensure_datasets, ensure_no_pii, ensure_single_select


class BQUnavailable(RuntimeError):
    """BigQuery credentials or client library are unavailable."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time, datetime.timedelta)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, bytes):
        return base64.b64encode(value).decode()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class BigQueryTools:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._client: Any = None

    def client(self) -> Any:
        if self._client is None:
            try:
                from google.cloud import bigquery
            except ImportError as exc:  # pragma: no cover
                raise BQUnavailable(
                    "google-cloud-bigquery is not installed; run `uv sync` in mcp-server/"
                ) from exc
            try:
                self._client = bigquery.Client(
                    project=self.cfg.bq_project, location=self.cfg.bq_location
                )
            except Exception as exc:
                raise BQUnavailable(
                    f"BigQuery credentials unavailable: {type(exc).__name__}: {exc} - "
                    "run `gcloud auth application-default login` locally, or attach a "
                    "service account to the deployment"
                ) from exc
        return self._client

    # ------------------------------------------------------------------ query
    def query(self, sql: str, max_rows: int | None = None) -> dict:
        from google.cloud import bigquery  # client() guarantees the import

        ensure_single_select(sql)
        ensure_no_pii(sql, self.cfg.pii_columns)
        ensure_datasets(sql, self.cfg.bq_dataset_allowlist)
        cap = int(max_rows) if max_rows else self.cfg.bq_max_rows
        if cap < 1 or cap > 100_000:
            raise GuardError("max_rows must be between 1 and 100000")

        needs_salt = "@case_salt" in sql.lower()
        if needs_salt and not self.cfg.case_salt:
            raise GuardError(
                "query references @case_salt but CASE_SALT is not configured on this "
                "server; set it in the server environment - never in the query text, "
                "prompts, or artifacts"
            )
        params: list[Any] = []
        if needs_salt:
            # The salt is bound server-side and never appears in the query text,
            # agent context, or artifacts.
            params.append(
                bigquery.ScalarQueryParameter("case_salt", "STRING", self.cfg.case_salt)
            )

        client = self.client()
        probe = client.query(
            sql,
            job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False),
            location=self.cfg.bq_location,
        )
        processed = probe.total_bytes_processed or 0
        if processed > self.cfg.bq_max_bytes:
            raise GuardError(
                f"dry run reports {processed:,} bytes, over the {self.cfg.bq_max_bytes:,} "
                "byte budget; add partition/date filters or narrow the scan - no override exists"
            )

        job_config = bigquery.QueryJobConfig(
            maximum_bytes_billed=self.cfg.bq_max_bytes,
        )
        if params:
            job_config.query_parameters = params
        job = client.query(sql, job_config=job_config, location=self.cfg.bq_location)
        result = job.result(max_results=cap)
        schema = [field.name for field in (job.schema or [])]
        rows = [{k: _jsonable(v) for k, v in dict(row).items()} for row in result]
        total = getattr(result, "total_rows", None)
        return {
            "job_id": job.job_id,
            "console_url": (
                f"https://console.cloud.google.com/bigquery"
                f"?project={self.cfg.bq_project}&j={job.job_id}"
            ),
            "statement_type": getattr(job, "statement_type", "SELECT"),
            "bytes_processed": processed,
            "bytes_budget": self.cfg.bq_max_bytes,
            "row_count": len(rows),
            "total_rows": total,
            "truncated": bool(total and total > len(rows)),
            "schema": schema,
            "rows": rows,
            "note": "cite job_id as evidence; percentiles are descriptive statistics, "
                    "not SLAs; null means unknown, never zero",
        }

    # ----------------------------------------------------------- discovery API
    def list_datasets(self) -> dict:
        client = self.client()
        datasets = []
        for ds in client.list_datasets():
            datasets.append(
                {
                    "dataset_id": ds.dataset_id,
                    "full_id": f"{ds.project}.{ds.dataset_id}",
                    "location": getattr(ds, "location", None) or self.cfg.bq_location,
                }
            )
        return {"count": len(datasets), "datasets": datasets}

    def list_tables(self, dataset: str, max_results: int = 200) -> dict:
        if not self.cfg.dataset_allowed(dataset):
            raise GuardError(f"dataset {dataset!r} is outside the configured allowlist")
        client = self.client()
        tables = []
        for t in client.list_tables(
            f"{self.cfg.bq_project}.{dataset}", max_results=int(max_results)
        ):
            tables.append(
                {
                    "table_id": t.table_id,
                    "full_table_id": f"{t.project}.{t.dataset_id}.{t.table_id}",
                    "table_type": getattr(t, "table_type", "TABLE"),
                }
            )
        return {"dataset": dataset, "count": len(tables), "tables": tables}

    def describe_table(self, dataset: str, table: str) -> dict:
        if not self.cfg.dataset_allowed(dataset):
            raise GuardError(f"dataset {dataset!r} is outside the configured allowlist")
        client = self.client()
        full = f"{self.cfg.bq_project}.{dataset}.{table}"
        t = client.get_table(full)
        partitioning = None
        if getattr(t, "time_partitioning", None):
            partitioning = {
                "type": t.time_partitioning.type,
                "field": t.time_partitioning.field,
            }
        return {
            "full_id": full,
            "table_type": t.table_type,
            "num_rows": t.num_rows,
            "size_bytes": t.size_bytes,
            "location": t.location,
            "time_partitioning": partitioning,
            "clustering_fields": list(t.clustering_fields or []),
            "schema": [
                {
                    "name": f.name,
                    "type": f.field_type,
                    "mode": f.mode,
                    "description": f.description,
                }
                for f in (t.schema or [])
            ],
            "console_url": (
                f"https://console.cloud.google.com/bigquery?project={self.cfg.bq_project}"
                f"&p={self.cfg.bq_project}&d={dataset}&t={table}&page=table"
            ),
            "note": "a name match is a candidate, not evidence; classify before use",
        }

    def search_catalog(self, term: str, max_rows: int = 500) -> dict:
        safe = term.replace("\\", "\\\\").replace("'", "''")
        sql = (
            f"SELECT table_catalog, table_schema, table_name, table_type "
            f"FROM `region-{self.cfg.bq_location}`.INFORMATION_SCHEMA.TABLES "
            f"WHERE LOWER(table_name) LIKE LOWER('%{safe}%') "
            f"OR LOWER(table_schema) LIKE LOWER('%{safe}%') "
            f"ORDER BY table_schema, table_name LIMIT {int(max_rows)}"
        )
        out = self.query(sql, max_rows=max_rows)
        out["search_term"] = term
        out["note"] = (
            "name-match search across the region's INFORMATION_SCHEMA; a hit is a "
            "candidate, not evidence - classify it, then verify on the cohort. Run a "
            "second pass with operational vocabulary (underwriting, KYC, medical, "
            "scheduling) - see reference/middle-layer-discovery.md"
        )
        return out

    def get_query_job(self, job_id: str) -> dict:
        client = self.client()
        job = client.get_job(job_id, location=self.cfg.bq_location)
        return {
            "job_id": job.job_id,
            "state": job.state,
            "statement_type": getattr(job, "statement_type", None),
            "created": str(job.created),
            "ended": str(job.ended or ""),
            "total_bytes_processed": job.total_bytes_processed,
            "total_bytes_billed": job.total_bytes_billed,
            "cache_hit": getattr(job, "cache_hit", None),
            "query": (job.query or "")[:2000],
            "console_url": (
                f"https://console.cloud.google.com/bigquery"
                f"?project={self.cfg.bq_project}&j={job.job_id}"
            ),
        }
