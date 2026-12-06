"""Read-only and privacy guards - the evidence rules, enforced mechanically.

These guards implement, in code, the discipline the product-journey-mapper
skill documents in reference/evidence-rules.md:

- discovery is strictly read-only: exactly one statement, it must start
  with SELECT or WITH; DML, DDL, CALL, scripting and multi-statement
  requests are refused (comments and string literals cannot hide them)
- nothing executes before a dry run reports bytes within the configured
  budget (bigquery_tools sets maximum_bytes_billed on the job as well)
- PII-named columns may not be projected raw; they only pass inside
  SHA256(...), ideally TO_HEX(SHA256(CONCAT(@case_salt, col))) so the
  pseudonymization salt stays server-side
- an optional dataset allowlist bounds which datasets can be referenced
"""
from __future__ import annotations

import re


class GuardError(ValueError):
    """A query violates a guard. The message is safe to show to any agent."""


# SELECT/WITH queries, optionally including read-only CREATE TEMP FUNCTION
# declarations (their body is a single SQL expression - no DML can run there;
# multi-statement requests are still refused).
_SINGLE_STATEMENT = re.compile(
    r"^\s*(select|with|create\s+temp\s+function)\b", re.IGNORECASE
)

# Keywords that must never appear once comments/strings are blanked. Word
# boundaries keep compound identifiers legal: `deleted_on`, `settlement_id`,
# `created_at` do not match. Refusals are deliberate: ask for an exemption,
# never a workaround.
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|call|create|drop|alter|truncate|grant|revoke|"
    r"export|load|copy|declare|set|begin|execute|assert|loop|while|raise|return|"
    r"break|continue|exception|procedure)\b",
    re.IGNORECASE,
)

# BigQuery allows CREATE TEMP FUNCTION inside a query; it is read-only and
# commonly needed for JSON extraction, so it is masked before the scan.
_CREATE_TEMP_FUNCTION = re.compile(r"\bcreate\s+temp\s+function\b", re.IGNORECASE)

# FROM/JOIN references: `proj.ds.tbl`, `ds.tbl`, optionally backticked.
_FROM_REF = re.compile(
    r"\b(?:from|join)\s+((?:`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\.(?:`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)){0,2})",
    re.IGNORECASE,
)


def _blank(sql: str) -> str:
    """Blank comments and string literals with spaces, preserving length.

    Quoted identifiers (backticks and double quotes) are kept: their contents
    must remain visible so identifier checks can see `phone` and "email_id".
    Offsets are preserved so every check works on the same view.
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":  # line comment
            j = sql.find("\n", i)
            j = n if j == -1 else j
            out.append(" " * (j - i))
            i = j
        elif ch == "/" and nxt == "*":  # block comment
            j = sql.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out.append(" " * (j - i))
            i = j
        elif ch == "'":  # string literal ('' escapes)
            j = i + 1
            closed = False
            while j < n:
                if sql[j] == "'" and j + 1 < n and sql[j + 1] == "'":
                    j += 2
                    continue
                if sql[j] == "'":
                    j += 1
                    closed = True
                    break
                j += 1
            if not closed:
                j = n  # unterminated literal: blank the rest, refuse nothing silently
            out.append(" " * (j - i))
            i = j
        elif ch in ('"', "`"):  # quoted identifier: keep verbatim
            j = sql.find(ch, i + 1)
            j = n if j == -1 else j + 1
            out.append(sql[i:j])
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def ensure_single_select(sql: str) -> None:
    """Refuse anything that is not exactly one read-only SELECT/WITH statement."""
    view = _blank(sql)
    body = view.strip().rstrip(";").strip()
    if ";" in body:
        raise GuardError(
            "only a single statement is allowed; scripts and multi-statement "
            "requests are refused (they can hide DML)"
        )
    if not _SINGLE_STATEMENT.match(view):
        raise GuardError(
            "statement must start with SELECT or WITH; only read-only queries are allowed"
        )
    masked = _CREATE_TEMP_FUNCTION.sub(lambda m: " " * len(m.group(0)), view)
    m = _FORBIDDEN.search(masked)
    if m:
        raise GuardError(
            f"forbidden keyword {m.group(0)!r}: the read-only guard refuses "
            "DML/DDL/CALL/scripting - no exceptions; ask for a reviewed change instead"
        )


def _sha256_spans(view: str) -> list[tuple[int, int]]:
    """Character spans of every sha256(...) call, including its arguments."""
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"sha256\s*\(", view, re.IGNORECASE):
        depth = 1
        i = m.end()
        start = m.start()
        while i < len(view) and depth:
            if view[i] == "(":
                depth += 1
            elif view[i] == ")":
                depth -= 1
            i += 1
        spans.append((start, i))
    return spans


def _is_alias(view: str, start: int) -> bool:
    """True when the identifier at `start` is preceded by an AS alias keyword."""
    prefix = view[max(0, start - 12):start]
    return bool(re.search(r"\bas\s+$", prefix, re.IGNORECASE))


def ensure_no_pii(sql: str, blocklist: frozenset[str]) -> None:
    """Refuse raw projection of PII-named columns; require SHA256 pseudonyms."""
    view = _blank(sql)
    spans = _sha256_spans(view)
    for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", view):
        ident = m.group(0).lower()
        segments = set(ident.split("_"))
        if ident not in blocklist and not (segments & blocklist):
            continue
        if any(a <= m.start() < b for a, b in spans):
            continue  # pseudonymized inside SHA256(...)
        if _is_alias(view, m.start()):
            continue  # an output name, not a raw projection: to_hex(...) as phone_hash
        raise GuardError(
            f"identifier {m.group(0)!r} matches the PII blocklist; project it as "
            f"TO_HEX(SHA256(CONCAT(@case_salt, {m.group(0)}))) or drop the column - "
            "raw PII never enters artifacts"
        )


def _dataset_of(ref: str) -> str | None:
    parts = [p.strip("`") for p in ref.split(".")]
    if len(parts) == 3:  # project.dataset.table
        return f"{parts[0]}.{parts[1]}"
    if len(parts) == 2:  # dataset.table
        return parts[0]
    return None  # a CTE name, a table function call, etc.


def ensure_datasets(sql: str, allowlist: tuple[str, ...]) -> None:
    """When a dataset allowlist is configured, bound every referenced dataset."""
    if not allowlist:
        return
    view = _blank(sql)
    allowed = {entry.lower() for entry in allowlist}
    for m in _FROM_REF.finditer(view):
        ds = _dataset_of(m.group(1))
        if ds is None:
            continue
        if ds.lower() not in allowed:
            raise GuardError(
                f"dataset {ds!r} is outside the configured allowlist; reachable "
                f"datasets: {', '.join(sorted(allowed))}"
            )
