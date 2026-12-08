"""Read-only BigQuery metadata and aggregate queries.

Every method builds its SQL from a fixed template (identifiers validated, user text passed
as query parameters), dry-runs anything that can scan data, enforces a per-query and
per-case byte cap, and returns the exact SQL so the trace can show it.

Measured costs on storm-wall-185017 (6 Dec 2026):
  region INFORMATION_SCHEMA.TABLES / COLUMNS search ......... ~10 MB
  dataset __TABLES__ (row counts, last modified) ............ 0 B
  COUNT(*) GROUP BY _PARTITIONTIME on Segment event tables .. 0 B
  region JOBS_BY_PROJECT usage, 7-14 days ................... ~2 GB  (batched once per case)
  region TABLE_STORAGE join ................................. ~11 GB (never used)
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings
from ..guards import Denied, human_bytes, is_noise_dataset, is_pii, safe_regex, table_ref

API = "https://bigquery.googleapis.com/bigquery/v2"


@dataclass
class QueryResult:
    sql: str
    rows: list[dict]
    bytes_processed: int = 0
    bytes_billed: int = 0
    ms: int = 0
    estimated_bytes: int | None = None
    source: str = "bigquery"
    notes: list[str] = field(default_factory=list)
    job_id: str | None = None


SERVICE_ACCOUNT_FILE = Path(__file__).resolve().parents[3] / "secrets" / "wisdom-ai-poc.json"


def _service_account_token(post=None) -> str:
    """Token from a service-account key (OWE_BQ_SERVICE_ACCOUNT_FILE, else secrets/wisdom-ai-poc.json), signed with the
    system openssl: no extra package and no gcloud. The key is read only here and never logged. Returns '' if absent."""
    import base64
    import json
    import os
    import subprocess
    import tempfile
    import urllib.parse

    from ..llm import _tls

    path = Path(os.environ.get("OWE_BQ_SERVICE_ACCOUNT_FILE") or SERVICE_ACCOUNT_FILE)
    if not path.is_file():
        return ""
    try:
        key = json.loads(path.read_text())
        if key.get("type") != "service_account":
            raise ValueError("not a service_account key")
        email, pem, uri = key["client_email"], key["private_key"], key.get("token_uri") or "https://oauth2.googleapis.com/token"
    except (ValueError, KeyError, OSError) as exc:
        raise Denied(f"BigQuery service-account key {path.name} is unreadable ({exc.__class__.__name__}).") from None
    b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")
    now = int(time.time())
    msg = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()) + b"." + b64(json.dumps(
        {"iss": email, "scope": "https://www.googleapis.com/auth/bigquery", "aud": uri, "iat": now,
         "exp": now + 3000}).encode())
    fd, tmp = tempfile.mkstemp()
    try:
        os.write(fd, pem.encode())
        os.close(fd)
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", tmp], input=msg, capture_output=True, timeout=20)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        raise Denied("openssl is needed to sign in with the BigQuery service-account key.") from None
    finally:
        os.unlink(tmp)
    if sig.returncode:
        raise Denied("The BigQuery service-account key could not sign a token request.")
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": (msg + b"." + b64(sig.stdout)).decode()}).encode()
    try:
        if post:
            res = post(uri, body)
        else:
            req = urllib.request.Request(uri, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
            res = json.load(urllib.request.build_opener(urllib.request.HTTPSHandler(context=_tls())).open(req, timeout=20))
    except Exception as exc:  # network, TLS or HTTP error: report the class only, never the request
        raise Denied(f"BigQuery service-account sign-in failed ({exc.__class__.__name__}).") from None
    if not res.get("access_token"):
        raise Denied("BigQuery service-account sign-in returned no token.")
    return res["access_token"]


class _Token:
    value = ""
    expires = 0.0

    @classmethod
    def get(cls) -> str:
        import os

        if os.environ.get("BQ_ACCESS_TOKEN"):
            return os.environ["BQ_ACCESS_TOKEN"]
        if cls.value and time.time() < cls.expires:
            return cls.value
        errors = []
        try:
            token = _service_account_token()
            if token:
                cls.value, cls.expires = token, time.time() + 40 * 60
                return token
        except Denied as exc:
            errors.append(str(exc))
        for cmd in (["gcloud", "auth", "print-access-token"],
                    ["gcloud", "auth", "application-default", "print-access-token"]):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{' '.join(cmd)}: {exc}")
                continue
            if out.returncode == 0 and out.stdout.strip():
                cls.value, cls.expires = out.stdout.strip(), time.time() + 40 * 60
                return cls.value
            errors.append(f"{' '.join(cmd)}: {out.stderr.strip()[:200]}")
        raise Denied("BigQuery is not authenticated. Run `gcloud auth login` (and be on VPN if required). "
                     + " | ".join(errors))


class RestBackend:
    """Talks to the BigQuery REST API with the user's own gcloud credentials."""

    name = "bigquery"

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            f"{API}{path}", data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": f"Bearer {_Token.get()}", "Content-Type": "application/json"})
        return self._send(req)

    def _get(self, path: str) -> dict:
        req = urllib.request.Request(f"{API}{path}", headers={"Authorization": f"Bearer {_Token.get()}"})
        return self._send(req)

    @staticmethod
    def _send(req) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            try:
                detail = json.loads(detail)["error"]["message"]
            except Exception:
                pass
            raise Denied(f"BigQuery {exc.code}: {str(detail)[:400]}") from exc
        except urllib.error.URLError as exc:
            raise Denied(f"BigQuery unreachable: {exc.reason}") from exc

    def run(self, kind: str, sql: str, params: dict, *, dry_run: bool, max_bytes: int) -> dict:
        body = {
            "query": sql, "useLegacySql": False, "dryRun": dry_run, "location": settings.bq_location,
            "maximumBytesBilled": str(max_bytes), "timeoutMs": 60000, "maxResults": 2000,
            "labels": {"app": "owe-source-discovery"},
        }
        if params:
            body["parameterMode"] = "NAMED"
            body["queryParameters"] = [
                {"name": k, "parameterType": {"type": "INT64" if isinstance(v, int) else "STRING"},
                 "parameterValue": {"value": str(v)}} for k, v in params.items()]
        res = self._post(f"/projects/{settings.bq_billing_project}/queries", body)
        if dry_run:
            return {"rows": [], "bytes_processed": int(res.get("totalBytesProcessed", 0))}
        job = res.get("jobReference", {})
        while not res.get("jobComplete", False):
            time.sleep(1.5)
            res = self._get(f"/projects/{job['projectId']}/queries/{job['jobId']}"
                            f"?location={job.get('location', settings.bq_location)}&timeoutMs=30000&maxResults=2000")
        fields = res.get("schema", {}).get("fields", [])
        rows = [_decode_row(fields, r) for r in res.get("rows", [])]
        return {"rows": rows, "bytes_processed": int(res.get("totalBytesProcessed", 0)),
                "bytes_billed": int(res.get("totalBytesBilled", 0)), "job_id": job.get("jobId")}


def _decode_value(fld: dict, v):
    if v is None:
        return None
    if fld.get("mode") == "REPEATED":
        return [_decode_value({**fld, "mode": "NULLABLE"}, x.get("v")) for x in v]
    t = fld.get("type")
    if t == "RECORD":
        return _decode_row(fld.get("fields", []), v)
    if t in ("INTEGER", "INT64"):
        return int(v)
    if t in ("FLOAT", "FLOAT64", "NUMERIC"):
        return float(v)
    if t == "TIMESTAMP":
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(v)))
    if t == "BOOLEAN":
        return v == "true"
    return v


def _decode_row(fields: list, row: dict) -> dict:
    return {f["name"]: _decode_value(f, c.get("v")) for f, c in zip(fields, row.get("f", []))}


NOISE_SQL = (r"^(beam_temp|temp_|test|z_|valkyrie_|fourier_te|flux_|practice|sharding|sanpshot|snapshot|demo_|"
             r"personas_)|(_test|_tmp_us|_uat|_uat_bronze|_uat_silver|_dev|_dev_web|_bkp.*)$|^(DE_test|DataMigrator.*|"
             r"Backup|Archive|Archival|Test|TestDP|StageUat|Medallion_Test)$")


class Warehouse:
    """High-level, guarded warehouse operations used by the agent's tools."""

    def __init__(self, backend=None):
        self.backend = backend or RestBackend()
        self.bytes_used = 0
        self.p = settings.bq_project
        self.region = f"`{self.p}.region-{settings.bq_location}.INFORMATION_SCHEMA"

    # -- execution with dry-run + caps -------------------------------------------------
    def _run(self, kind: str, sql: str, params: dict | None = None, *, scans_data: bool = False,
             cap: int | None = None) -> QueryResult:
        cap = min(cap or settings.bq_max_bytes_per_query, settings.bq_max_bytes_per_query)
        remaining = settings.bq_max_bytes_per_case - self.bytes_used
        if remaining <= 0:
            raise Denied(f"case byte budget of {human_bytes(settings.bq_max_bytes_per_case)} is used up")
        cap = min(cap, remaining)
        est = None
        if scans_data:
            dry = self.backend.run(kind, sql, params or {}, dry_run=True, max_bytes=cap)
            est = dry["bytes_processed"]
            if est > cap:
                raise Denied(f"dry run estimates {human_bytes(est)}, above the cap of {human_bytes(cap)}; "
                             "narrow the window or pick a partitioned table")
        t0 = time.time()
        res = self.backend.run(kind, sql, params or {}, dry_run=False, max_bytes=max(cap, 11 * 1024**2))
        billed = res.get("bytes_billed", res.get("bytes_processed", 0))
        self.bytes_used += billed
        return QueryResult(sql=_inline(sql, params), rows=res["rows"], bytes_processed=res.get("bytes_processed", 0),
                           bytes_billed=billed, ms=int((time.time() - t0) * 1000), estimated_bytes=est,
                           source=getattr(self.backend, "name", "bigquery"), job_id=res.get("job_id"))

    # -- discovery operations -----------------------------------------------------------
    def find_tables(self, pattern: str, include_noise: bool = False, limit: int = 60) -> QueryResult:
        pat = safe_regex(pattern)
        noise = "" if include_noise else "AND NOT REGEXP_CONTAINS(table_schema, @noise)"
        sql = (f"SELECT table_schema AS dataset, table_name AS table, table_type\n"
               f"FROM {self.region}.TABLES`\n"
               f"WHERE REGEXP_CONTAINS(LOWER(table_name), @pat) {noise}\n"
               f"  AND NOT ENDS_WITH(table_name, '_view')\nLIMIT 400")
        params = {"pat": pat} | ({} if include_noise else {"noise": NOISE_SQL})
        res = self._run("find_tables", sql, params)
        res.rows = [r for r in res.rows if include_noise or not is_noise_dataset(r["dataset"])][:limit * 3]
        return res

    def find_columns(self, pattern: str, dataset_pattern: str | None = None, limit: int = 80) -> QueryResult:
        pat = safe_regex(pattern)
        params = {"pat": pat, "noise": NOISE_SQL}
        ds = ""
        if dataset_pattern:
            params["ds"] = safe_regex(dataset_pattern)
            ds = "AND REGEXP_CONTAINS(LOWER(table_schema), @ds)"
        sql = (f"SELECT table_schema AS dataset, table_name AS table, column_name AS column, data_type,\n"
               f"       is_partitioning_column = 'YES' AS is_partition\n"
               f"FROM {self.region}.COLUMNS`\n"
               f"WHERE REGEXP_CONTAINS(LOWER(column_name), @pat) {ds}\n"
               f"  AND NOT REGEXP_CONTAINS(table_schema, @noise) AND NOT ENDS_WITH(table_name, '_view')\nLIMIT 600")
        res = self._run("find_columns", sql, params)
        res.rows = [r for r in res.rows if not is_noise_dataset(r["dataset"])]
        return res

    def dataset_tables(self, dataset: str, names: list[str] | None = None) -> QueryResult:
        _, ds, _ = table_ref(f"{dataset}.x", self.p)
        where = ""
        params = {}
        if names:
            where = "WHERE table_id IN UNNEST(SPLIT(@names, ','))"
            params["names"] = ",".join(n for n in names if n.replace("_", "").replace("-", "").isalnum())
        sql = (f"SELECT table_id AS table, row_count, ROUND(size_bytes/POW(1024,3), 2) AS size_gb,\n"
               f"       TIMESTAMP_MILLIS(last_modified_time) AS last_modified\n"
               f"FROM `{self.p}.{ds}.__TABLES__` {where}\nORDER BY last_modified_time DESC LIMIT 500")
        return self._run("dataset_tables", sql, params)

    def describe(self, ref: str) -> QueryResult:
        p, ds, t = table_ref(ref, self.p)
        sql = (f"SELECT c.column_name AS column, c.data_type, c.is_partitioning_column = 'YES' AS is_partition,\n"
               f"       c.clustering_ordinal_position AS cluster_pos, d.description\n"
               f"FROM `{p}.{ds}.INFORMATION_SCHEMA.COLUMNS` c\n"
               f"LEFT JOIN `{p}.{ds}.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS` d\n"
               f"  ON d.table_name = c.table_name AND d.field_path = c.column_name\n"
               f"WHERE c.table_name = @t ORDER BY c.ordinal_position")
        res = self._run("describe", sql, {"t": t})
        for r in res.rows:
            r["pii"] = is_pii(r["column"])
        return res

    def table_info(self, ref: str) -> dict:
        p, ds, t = table_ref(ref, self.p)
        res = self.dataset_tables(ds, [t])
        return res.rows[0] if res.rows else {}

    def _partition_filter(self, cols: list[dict], days: int) -> tuple[str, str | None]:
        part = next((c for c in cols if c.get("is_partition")), None)
        if not part:
            return "", None
        name, typ = part["column"], (part.get("data_type") or "").upper()
        if typ == "DATE":
            return f"{name} >= DATE_SUB(CURRENT_DATE(), INTERVAL {days} DAY)", name
        if typ == "DATETIME":
            return f"{name} >= DATETIME_SUB(CURRENT_DATETIME(), INTERVAL {days} DAY)", name
        if typ == "TIMESTAMP":
            return f"{name} >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days} DAY)", name
        return "", name

    def profile_column(self, ref: str, column: str, days: int, cols: list[dict]) -> QueryResult:
        p, ds, t = table_ref(ref, self.p)
        if is_pii(column):
            raise Denied(f"'{column}' looks like personal data; OWE never samples PII columns")
        if column not in {c["column"] for c in cols}:
            raise Denied(f"column '{column}' does not exist on {ds}.{t}")
        days = max(1, min(int(days), 30))
        pf, _ = self._partition_filter(cols, days)
        where = f"WHERE {pf}" if pf else ""
        sql = (f"SELECT CAST({column} AS STRING) AS value, COUNT(*) AS n\n"
               f"FROM `{p}.{ds}.{t}` {where}\nGROUP BY value ORDER BY n DESC LIMIT 40")
        res = self._run("profile", sql, scans_data=True, cap=3 * 1024**3)
        if not pf:
            res.notes.append("table is not partitioned: scanned the whole column")
        return res

    def freshness(self, ref: str, column: str, cols: list[dict]) -> QueryResult:
        p, ds, t = table_ref(ref, self.p)
        if column not in {c["column"] for c in cols}:
            raise Denied(f"column '{column}' does not exist on {ds}.{t}")
        pf, _ = self._partition_filter(cols, 7)
        where = f"WHERE {pf}" if pf else ""
        sql = (f"SELECT MAX({column}) AS latest, COUNT(*) AS rows_7d\n"
               f"FROM `{p}.{ds}.{t}` {where}")
        return self._run("freshness", sql, scans_data=True, cap=2 * 1024**3)

    def event_volume(self, ref: str, days: int = 14) -> QueryResult:
        p, ds, t = table_ref(ref, self.p)
        days = max(1, min(int(days), 60))
        sql = (f"SELECT DATE(_PARTITIONTIME) AS day, COUNT(*) AS events\n"
               f"FROM `{p}.{ds}.{t}`\nWHERE _PARTITIONTIME >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days} DAY)\n"
               f"GROUP BY day ORDER BY day")
        return self._run("event_volume", sql, scans_data=True, cap=256 * 1024**2)

    def usage(self, refs: list[str], days: int = 7) -> QueryResult:
        pairs = []
        for ref in refs[:25]:
            _, ds, t = table_ref(ref, self.p)
            pairs.append(f"{ds}.{t}")
        days = max(1, min(int(days), 14))
        sql = (f"SELECT CONCAT(rt.dataset_id, '.', rt.table_id) AS table, COUNT(DISTINCT user_email) AS readers,\n"
               f"       COUNT(*) AS queries, MAX(creation_time) AS last_read\n"
               f"FROM {self.region}.JOBS_BY_PROJECT`, UNNEST(referenced_tables) rt\n"
               f"WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days} DAY) AND job_type = 'QUERY'\n"
               f"  AND CONCAT(rt.dataset_id, '.', rt.table_id) IN UNNEST(SPLIT(@tables, ','))\n"
               f"GROUP BY table ORDER BY readers DESC")
        return self._run("usage", sql, {"tables": ",".join(pairs)}, scans_data=True, cap=5 * 1024**3)


def _inline(sql: str, params: dict | None) -> str:
    """SQL as it ran, with parameters shown inline for reading (not for execution)."""
    out = sql
    for k, v in (params or {}).items():
        shown = v if len(str(v)) < 90 else str(v)[:87] + "..."
        out = out.replace(f"@{k}", f"r'{shown}'" if k in {"pat", "noise", "ds"} else f"'{shown}'")
    return out
