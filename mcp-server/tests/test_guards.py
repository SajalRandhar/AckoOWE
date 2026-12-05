"""Guard tests for acko-owe-data. Run: python tests/test_guards.py (or pytest).

No credentials or network needed - these test the enforcement logic only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from acko_owe_mcp.guards import (  # noqa: E402
    GuardError,
    _blank,
    ensure_datasets,
    ensure_no_pii,
    ensure_single_select,
)

PII = frozenset(
    "phone mobile contact_number email email_id pan aadhaar dob address ip_address "
    "device_id imei whatsapp_number gstin passport_no driving_license".split()
)

# Read-only shapes the guard must accept.
ACCEPT_QUERIES = [
    "SELECT 1",
    "  with x as (select 1 as a) select a from x  ",
    "select * from t;",
    "-- a comment\nselect 1 from t",
    "/* delete from t where x=1 */ select 1",
    "select 'insert into' as literal from t",  # keywords inside strings are inert
    "select `deleted_on`, settlement_id, created_at from t",  # word boundaries hold
    "select case when a = 1 then 'x' else 'y' end from t",
    "select 'a' from t; -- trailing comment\n",  # the ';' is the only separator
    "create temp function jse(x string) returns string as (x) select jse('{}') as j",
]

# Anything that mutates, scripts, or smuggles a second statement must be refused.
REJECT_QUERIES = [
    "insert into t values (1)",
    "update t set a = 1",
    "delete from t",
    "merge into t using s on t.id = s.id when matched then update set a = 1",
    "call some_procedure()",
    "create table x as select 1",
    "drop table t",
    "truncate table t",
    "grant select on t to user",
    "export data options(uri='gs://b/x') as select 1",
    "declare x int64; set x = 1; select x",  # scripting
    "select 1; select 2",  # multi-statement
    "select 1; drop table t",
    "select 1 where true union all select 2; delete from t",
    "-- select 1\nupdate t set a = 1",  # comment camouflage
    "/* select 1 */ delete from t",
    "alter table t add column x int64",
    "with x as (select 1) select * from x; call p()",
]

# Raw projection of PII-named columns must be refused.
PII_REJECT = [
    "select phone from t",
    "select customer_phone from t",  # underscore segment match
    "select email_id, amount from t",
    "select `phone` from t",  # backticked identifiers are still visible
    "select to_hex(sha256(x)) from t where phone = 'x'",  # raw use in WHERE
    "select aadhaar from t",
    "select * from t where exists (select 1 from u where u.device_id = t.id)",
]

# Pseudonymized shapes must pass.
PII_ACCEPT = [
    "select to_hex(sha256(concat(@case_salt, phone))) as case_hash from t",
    "select to_hex(SHA256(CONCAT('salt:', email_id))) as h from t",
    "select to_hex(sha256(concat(@case_salt, customer_phone))) as h from t",
    "select to_hex(sha256(phone)) as phone_hash from t",  # alias after AS is fine
    "select 'phone number removed' as note from t",  # inside a string literal
]

ALLOWLIST = (
    "payinservice_silver",
    "storm-wall-185017.payinservice_silver",
    "region-asia-south1.information_schema",  # region metadata used by bq_search_catalog
)

DATASET_OK = (
    "select * from payinservice_silver.payment",
    "select * from `storm-wall-185017`.payinservice_silver.payment",
    "select * from `region-asia-south1`.INFORMATION_SCHEMA.TABLES",
    "with x as (select 1) select * from payinservice_silver.payment join x on true",
)

DATASET_DENY = (
    "select * from other_dataset.payment",
    "select * from `storm-wall-185017`.secret_dataset.x",
    "select * from p.public.secret_dataset.y join payinservice_silver.payment using (id)",
)


def test_blank_preserves_offsets_and_blanks_strings() -> None:
    sql = "select 'phone' from t -- phone\n/* email */ where a = 1"
    view = _blank(sql)
    assert len(view) == len(sql)
    assert "'phone'" not in view
    assert "--" not in view
    assert "from t" in view
    assert "where a = 1" in view
    # a PII word that lives only inside a string/comment must not be flagged
    ensure_no_pii(sql, PII)


def test_accepts_read_only() -> None:
    for sql in ACCEPT_QUERIES:
        ensure_single_select(sql)
        ensure_no_pii(sql, PII)


def test_rejects_writes_and_scripts() -> None:
    for sql in REJECT_QUERIES:
        try:
            ensure_single_select(sql)
        except GuardError:
            continue
        raise AssertionError(f"should have been refused: {sql!r}")


def test_pii_guard() -> None:
    for sql in PII_REJECT:
        try:
            ensure_no_pii(sql, PII)
        except GuardError:
            continue
        raise AssertionError(f"should have been refused: {sql!r}")
    for sql in PII_ACCEPT:
        ensure_no_pii(sql, PII)


def test_dataset_allowlist() -> None:
    for sql in DATASET_OK:
        ensure_datasets(sql, ALLOWLIST)
    for sql in DATASET_DENY:
        try:
            ensure_datasets(sql, ALLOWLIST)
        except GuardError:
            continue
        raise AssertionError(f"should have been refused: {sql!r}")
    # no allowlist configured -> no restriction
    for sql in DATASET_DENY:
        ensure_datasets(sql, ())


def run_all() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as exc:
                failures += 1
                print(f"FAIL {name}: {exc}")
    print("=" * 60)
    print("ALL GUARD TESTS PASSED" if not failures else f"{failures} FAILURES")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run_all())
