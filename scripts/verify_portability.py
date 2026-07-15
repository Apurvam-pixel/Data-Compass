#!/usr/bin/env python3
"""Standalone portability verification script.

Demonstrates, outside of the pytest/unittest suite, that Data Compass
does not depend on any single hard-coded machine-specific path: it
initializes a full workspace (config -> directories -> logging ->
database) against several independent temporary "workspace roots"
(standing in for different machines/drives/usernames) and confirms each
is isolated and correctly bootstrapped.

Usage:
    python scripts/verify_portability.py

Exits 0 and prints a summary on success; exits 1 and prints the failure
on any problem. Requires no network access and no GitHub/Claude Code.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# Allow running directly from a source checkout without installing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from data_compass.cli.main import main as cli_main  # noqa: E402
from data_compass.storage import database_status  # noqa: E402


def verify() -> bool:
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        roots = [
            base / f"simulated_machine_{i}" / "Users" / f"person_{i}" / "DataCompassWorkspace"
            for i in range(3)
        ]

        for root in roots:
            exit_code = cli_main(["--workspace-root", str(root), "init"])
            db_status = database_status(root / "database" / "data_compass.db")
            success = (
                exit_code == 0
                and root.exists()
                and db_status["exists"]
                and "0001_initial" in db_status["applied_migrations"]
            )
            print(f"[{'OK' if success else 'FAIL'}] workspace root: {root}")
            ok = ok and success

        # Confirm no cross-contamination between simulated machines.
        for root in roots:
            status = database_status(root / "database" / "data_compass.db")
            for other in roots:
                if other != root and str(other) in status["path"]:
                    print(f"[FAIL] workspace path leaked across roots: {root} vs {other}")
                    ok = False

    return ok


if __name__ == "__main__":
    result = verify()
    if result:
        print("\nPortability verification PASSED: no hard-coded machine-specific path detected.")
        sys.exit(0)
    print("\nPortability verification FAILED.")
    sys.exit(1)
