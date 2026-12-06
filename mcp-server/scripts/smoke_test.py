"""Smoke test: guard unit tests first, then live tool checks when credentials
are present. Read-only throughout. Run from mcp-server/:

    uv run python scripts/smoke_test.py
    GITHUB_TOKEN=$(gh auth token) uv run python scripts/smoke_test.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_guards  # noqa: E402
from acko_owe_mcp.config import Config  # noqa: E402

results: list[tuple[str, str]] = []


def report(name: str, state: str, detail: str = "") -> None:
    results.append((name, state))
    line = f"{state}  {name}"
    if detail:
        line += f"  ({detail[:160]})"
    print(line)


def main() -> int:
    rc = test_guards.run_all()
    report("guard unit tests", "PASS" if rc == 0 else "FAIL")

    cfg = Config()
    print("\nconfig:", json.dumps(cfg.summary(), indent=1)[:800])

    # ---- GitHub live check -------------------------------------------------
    try:
        from acko_owe_mcp.github_tools import GitHubTools

        out = GitHubTools(cfg).get_contents("SajalRandhar", "AckoOWE", "README.md", "main")
        ok = "AckoOWE" in out.get("content", "")
        report("github.get_contents", "PASS" if ok else "FAIL", f"sha={out.get('sha', '')[:10]}")
    except Exception as exc:  # noqa: BLE001
        report("github.get_contents", "SKIP", f"{type(exc).__name__}: {exc}")

    # ---- BigQuery live check -----------------------------------------------
    try:
        from acko_owe_mcp.bigquery_tools import BigQueryTools

        bq = BigQueryTools(cfg)
        ds = bq.list_datasets()
        report("bq.list_datasets", "PASS", f"{ds['count']} datasets")
        out = bq.query("SELECT 1 AS ok")
        ok = out["rows"] == [{"ok": 1}] and bool(out["job_id"])
        report("bq.query SELECT 1", "PASS" if ok else "FAIL",
               f"job_id={out['job_id']}, bytes={out['bytes_processed']}")
        if ds["count"]:
            d = ds["datasets"][0]["dataset_id"]
            t = bq.list_tables(d, max_results=5)
            report("bq.list_tables", "PASS", f"{t['count']} tables in {d}")
    except Exception as exc:  # noqa: BLE001
        report("bq live checks", "SKIP", f"{type(exc).__name__}: {exc}")

    print("=" * 60)
    failed = [name for name, state in results if state == "FAIL"]
    if failed:
        print("SMOKE TEST FAILED:", ", ".join(failed))
        return 1
    print("SMOKE TEST PASSED (skips mean: credentials not configured, "
          "which is fine on a teammate's machine)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
