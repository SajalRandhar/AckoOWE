"""GBQ feature: Vahan upload attempts per issued car/bike policy, with BigQuery source attribution.

Reads two Google BigQuery (GBQ) tables and sends no requests to Vahan or any partner:
  * issuance: Structured.MotorAll1 (one row per issued car/bike policy_number with an issue_date)
  * attempts: DataMigrator.acko_autopolicy_uploadstatus (rows per policy + attempt id; `id` is the attempt id)

Validated against production metadata on 8 Dec 2026 (see CAVEATS). `SCHEDULED` is a status only; it is not evidence
that an upload ran.
"""
import os
import re
from datetime import date
from hashlib import sha256
from pathlib import Path

LOCATION = 'asia-south1'
PROJECT = 'storm-wall-185017'
ISSUANCE_TABLE = f'{PROJECT}.Structured.MotorAll1'
UPLOAD_STATUS_TABLE = f'{PROJECT}.DataMigrator.acko_autopolicy_uploadstatus'
NO_RECORD = 'NO_QUALIFYING_VAHAN_RECORD'
SOURCE_TYPE = 'gbq'
TEMPLATE = Path(__file__).with_suffix('.sql').read_text()
_TABLE = re.compile(r'[a-z][a-z0-9-]+\.[A-Za-z_][A-Za-z_0-9]*\.[A-Za-z_][A-Za-z_0-9]*')

CAVEATS = [
    "`id` is treated as the Vahan attempt id: it maps to exactly one policy_number and repeats across status updates "
    "(25.4M ids over 33.0M rows). The table has no column named for a Vahan attempt; confirm with the table owner.",
    'Status meaning is the recorded Auto Policy status. Per the project owner (8 Dec 2026), `SUCCESS` is confirmation. '
    '`SCHEDULED` is not evidence that an upload ran.',
    'Attempt time is the earliest created_on for the policy + attempt id; the status comes from the most recently '
    'updated row. Status history can be incomplete when source rows are updated in place.',
    'Rows with a null or blank policy_number or a null id cannot be attributed to an attempt and are excluded.',
]

FINAL = {
    # Every qualifying attempt with its status and calendar days since issuance.
    'attempts': """SELECT
  policy_number, issue_date, vahan_attempt_id, attempt_created_on, status, upload_endpoint,
  last_updated_on, days_since_issuance, status = 'SCHEDULED' AS scheduled_without_upload_evidence
FROM joined
WHERE vahan_attempt_id IS NOT NULL
ORDER BY policy_number, attempt_created_on, vahan_attempt_id""",
    # Aggregate only: policies per final status with the median days since issuance. No policy numbers returned.
    'summary': f""", per_policy AS (
  SELECT
    policy_number,
    IF(vahan_attempt_id IS NULL, '{NO_RECORD}', status) AS status,
    days_since_issuance
  FROM joined
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY policy_number
    ORDER BY COALESCE(last_updated_on, attempt_created_on) DESC, vahan_attempt_id DESC
  ) = 1
)
SELECT
  status, COUNT(*) AS policies,
  APPROX_QUANTILES(days_since_issuance, 100)[OFFSET(50)] AS p50_days_since_issuance,
  status = 'SCHEDULED' AS scheduled_without_upload_evidence
FROM per_policy
GROUP BY status
ORDER BY policies DESC""",
    # One status per policy: latest last_updated_on (created time as fallback); NO_QUALIFYING_VAHAN_RECORD if none.
    'policy': f"""SELECT
  policy_number, issue_date,
  IF(vahan_attempt_id IS NULL, '{NO_RECORD}', status) AS status,
  vahan_attempt_id, attempt_created_on, upload_endpoint, days_since_issuance,
  status = 'SCHEDULED' AS scheduled_without_upload_evidence
FROM joined
QUALIFY ROW_NUMBER() OVER (
  PARTITION BY policy_number
  ORDER BY COALESCE(last_updated_on, attempt_created_on) DESC, vahan_attempt_id DESC
) = 1
ORDER BY policy_number""",
}


def _table(value, name):
    if not _TABLE.fullmatch(value):
        raise ValueError(f'{name} must be a project.dataset.table.')
    return value


def _day(value, name):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be an ISO date (YYYY-MM-DD).') from None


def render_sql(mode='attempts', *, issued_from=None, issued_to=None, issuance_table=ISSUANCE_TABLE,
               upload_status_table=UPLOAD_STATUS_TABLE):
    """Render the read-only query. `issued_from`/`issued_to` (inclusive) bound issuance to keep scans small."""
    if mode not in FINAL:
        raise ValueError("mode must be 'summary', 'attempts' or 'policy'.")
    bounds = []
    if issued_from:
        bounds.append(f"AND issue_date >= DATE '{_day(issued_from, 'issued_from')}'")
    if issued_to:
        bounds.append(f"AND issue_date <= DATE '{_day(issued_to, 'issued_to')}'")
    return (TEMPLATE.replace('__ISSUANCE_TABLE__', _table(issuance_table, 'issuance_table'))
            .replace('__UPLOAD_STATUS_TABLE__', _table(upload_status_table, 'upload_status_table'))
            .replace('__ISSUED_RANGE__', '\n    '.join(bounds))
            .replace('__FINAL_SELECT__', FINAL[mode]))


def attribution(sql, *, job_id=None, observed_at=None):
    """Source attribution for a result: every figure traces to these GBQ tables, query hash and job."""
    return dict(
        source_type=SOURCE_TYPE, project=PROJECT, location=LOCATION, job_id=job_id, observed_at=observed_at,
        query_hash=sha256(sql.encode()).hexdigest(),
        tables=[
            dict(ref=ISSUANCE_TABLE, role='issuance', key='policy_number (trimmed)', time_column='issue_date'),
            dict(ref=UPLOAD_STATUS_TABLE, role='upload attempts', key='policy_number (trimmed) + id',
                 time_column='created_on, last_updated_on'),
        ],
        caveats=CAVEATS,
    )


def result(mode, rows, sql, *, job_id, observed_at=None, limit=100):
    """Shape a query result for agents. Raw policy numbers never leave this function: they become `policy_ref`."""
    out = []
    for row in rows[:limit]:
        row = dict(row)
        number = row.pop('policy_number', None)
        if number is not None:
            row['policy_ref'] = sha256(str(number).encode()).hexdigest()[:12]
        out.append(row)
    return dict(mode=mode, rows=out, row_count=len(rows), truncated=len(rows) > limit,
                source=attribution(sql, job_id=job_id, observed_at=observed_at), caveats=CAVEATS)


def source_records():
    """Discovery `record_source` shaped entries for the two GBQ tables (confidence reflects the validation done)."""
    return [
        dict(kind='table', ref=UPLOAD_STATUS_TABLE.split('.', 1)[1], key='policy_number + id (attempt)',
             how="status of the latest-updated row per policy_number + id; attempt time = MIN(created_on)",
             confidence=0.8, caveats=CAVEATS, tags=['gbq', 'vahan', 'upload-status']),
        dict(kind='table', ref=ISSUANCE_TABLE.split('.', 1)[1], key='policy_number',
             how="issued car/bike policy: vehicle_type IN ('car','bike') AND issue_date IS NOT NULL",
             confidence=0.9, caveats=['Issue date has day-level precision; same-day attempts qualify.'],
             tags=['gbq', 'vahan', 'issuance']),
    ]


if __name__ == '__main__':
    import sys
    args = sys.argv[1:]
    try:
        print(render_sql(args[0] if args else 'attempts', issued_from=os.environ.get('ISSUED_FROM') or None,
                         issued_to=os.environ.get('ISSUED_TO') or None))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
