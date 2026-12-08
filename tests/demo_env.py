"""Hermetic environment for OWE's test suite. Import before any ``owe`` import.

``unittest discover`` imports every test module before running a single test, and
``owe/discovery/config.py`` freezes the environment at import time (class-body reads of
``os.environ``, module-level ``DATA_DIR``; ``atlas.ATLAS_DIR`` likewise). Whichever test
module is imported first therefore decides the gateway URL, the discovery mode and the
data directories for the whole process. On a machine with a real ``.env`` and ``.owe/``,
a module imported before ``test_owe_discovery`` froze the real Bifrost gateway, the real
``.owe/discovery`` casebook and the shared ``atlas/`` — the discovery tests then failed,
and the runs wrote test cases into the real casebook and seeded fixtures into the
committed atlas.

Every test module imports this module before importing anything under ``owe/`` or
``analyst_agent/``, so the environment is hermetic regardless of import order:

    python3 -m unittest discover -s tests -t tests
"""
import os
import tempfile
from pathlib import Path

PORT = 8097
ROOT = Path(__file__).resolve().parents[1]

# One throwaway tree per test process, shared by every module that imports this, so the
# pinned environment is identical no matter which module is imported first.
_existing = os.environ.get("OWE_TEST_TMP")
TMP = Path(_existing) if _existing and Path(_existing).is_dir() else Path(tempfile.mkdtemp(prefix="owe-dx-"))
os.environ["OWE_TEST_TMP"] = str(TMP)
os.environ.update(
    OWE_DISCOVERY_MODE="demo",
    OWE_DISCOVERY_DATA=str(TMP / "dx"),
    OWE_ATLAS_DIR=str(TMP / "atlas"),
    OWE_BIFROST_BASE_URL=f"http://127.0.0.1:{PORT}",
    OWE_BIFROST_API_KEY="sk-bf-testkey12345",
)
