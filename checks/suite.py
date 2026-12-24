"""Refuse an empty test run, skipped checks, unexpected successes or absent test modules."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    suite = unittest.TestSuite()
    checks = {
        "test_evidence.py",
        "test_plan.py",
        "test_check_run.py",
        "test_selection.py",
        "test_junit_evidence.py",
        "test_pr_guard.py",
        "test_synthesize.py",
        "test_boundary.py",
        "test_checks.py",
        "test_verify_gate.py",
    }
    files = sorted((ROOT / "tests").glob("test_*.py"))
    if not checks.issubset({path.name for path in files}):
        raise SystemExit("A required suite is missing")
    for path in files:
        found = unittest.TestLoader().discover(str(path.parent), pattern=path.name)
        if not found.countTestCases():
            raise SystemExit(f"No cases in {path.name}")
        suite.addTests(found)
    count = suite.countTestCases()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    ok = (
        count == result.testsRun
        and result.wasSuccessful()
        and not result.skipped
        and not result.expectedFailures
        and not result.unexpectedSuccesses
    )
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as report:
            report.write(f"### {sys.platform} · Python {sys.version.split()[0]}\n\n")
            report.write(
                f"{result.testsRun}/{count} run, {len(result.failures)} failures, "
                f"{len(result.errors)} errors, {len(result.skipped)} skipped, "
                f"{len(result.unexpectedSuccesses)} unexpected successes.\n"
            )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
