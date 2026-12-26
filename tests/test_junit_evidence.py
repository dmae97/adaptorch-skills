"""Unit and CLI tests for the safe JUnit XML verification adapter."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.junit_evidence import evaluate_junit, parse_junit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "junit_evidence.py"
SNAP_A = {"revision": "a" * 40, "diff_sha256": "b" * 64}
SNAP_B = {"revision": "c" * 40, "diff_sha256": "d" * 64}


def _run_cli(*args: str, stdin_bytes: bytes = b"") -> tuple[int, dict[str, object]]:
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), *args],
        input=stdin_bytes,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if proc.stderr:
        raise AssertionError(f"Unexpected stderr: {proc.stderr!r}")
    return proc.returncode, json.loads(proc.stdout)


class JUnitEvidenceTests(unittest.TestCase):
    def test_pass_fail_skip_empty_and_multi_failure(self) -> None:
        passing = b'<testsuite tests="2" failures="0" errors="0" skipped="0"><testcase classname="pkg" name="a"/><testcase classname="pkg" name="b"/></testsuite>'
        res = evaluate_junit(passing, recorded=SNAP_A, current=SNAP_A, exit_code=0)
        self.assertEqual((res["verdict"], res["reason"]), ("pass", "observed_pass"))

        multi_fail = (
            b'<testsuite tests="1" failures="2" errors="0" skipped="0">'
            b'<testcase classname="pkg" name="t1">'
            b'<failure message="secret_value_1">trace_1</failure>'
            b'<failure message="secret_value_2">trace_2</failure>'
            b"</testcase></testsuite>"
        )
        res_fail = evaluate_junit(multi_fail, recorded=SNAP_A, current=SNAP_A, exit_code=1)
        self.assertEqual((res_fail["verdict"], res_fail["reason"]), ("fail", "test_failure"))
        self.assertEqual(res_fail["counts"]["total"], 1)
        self.assertEqual(res_fail["counts"]["failed"], 1)
        self.assertNotIn("secret_value", json.dumps(res_fail))

        skipped = b'<testsuite tests="1" skipped="1"><testcase classname="pkg" name="s"><skipped message="no"/></testcase></testsuite>'
        res_skip = evaluate_junit(skipped, recorded=SNAP_A, current=SNAP_A, exit_code=0)
        self.assertEqual((res_skip["verdict"], res_skip["reason"]), ("inconclusive", "all_skipped"))

        empty = b'<testsuites><testsuite tests="0"></testsuite></testsuites>'
        res_empty = evaluate_junit(empty, recorded=SNAP_A, current=SNAP_A, exit_code=0)
        self.assertEqual((res_empty["verdict"], res_empty["reason"]), ("inconclusive", "no_tests"))

    def test_scoped_requested_ids_and_stale_snapshot(self) -> None:
        xml = (
            b'<testsuite tests="2" failures="0" errors="0" skipped="1">'
            b'<testcase classname="shipping.rates" name="test_standard"/>'
            b'<testcase classname="shipping.rates" name="test_express"><skipped/></testcase>'
            b"</testsuite>"
        )
        ok = evaluate_junit(
            xml,
            recorded=SNAP_A,
            current=SNAP_A,
            requested_ids=["shipping.rates.test_standard"],
            include_observation=True,
        )
        self.assertEqual((ok["verdict"], ok["scope"]), ("pass", "requested"))
        self.assertIn("observation", ok)

        gap = evaluate_junit(
            xml,
            recorded=SNAP_A,
            current=SNAP_A,
            requested_ids=["shipping.rates.test_express"],
        )
        self.assertEqual((gap["verdict"], gap["reason"], gap["missing_count"]), ("inconclusive", "coverage_gap", 1))

        stale = evaluate_junit(xml, recorded=SNAP_A, current=SNAP_B)
        self.assertEqual((stale["verdict"], stale["reason"]), ("inconclusive", "stale"))

    def test_reject_unsafe_inconsistent_and_oversized_xml(self) -> None:
        snap_json = json.dumps(SNAP_A)
        for payload, reason in [
            (b'<!DOCTYPE foo><testsuite tests="0"/>', "unsafe_xml"),
            (b'<!ENTITY x "y"><testsuite tests="0"/>', "unsafe_xml"),
            (b'<testsuite tests="5"><testcase classname="a" name="b"/></testsuite>', "inconsistent_junit"),
            (b'<testsuite tests="1" failures="0"><testcase classname="a" name="b"><failure/></testcase></testsuite>', "inconsistent_junit"),
            (b'<testsuite tests="1" failures="1"><testcase classname="a" name="b"/></testsuite>', "inconsistent_junit"),
            (b"<notjunit/>", "invalid_junit"),
            (b"x" * (2 * 1024 * 1024 + 1), "too_large"),
        ]:
            code, res = _run_cli(
                "--junit", "-", "--recorded", snap_json, "--current", snap_json, stdin_bytes=payload
            )
            self.assertEqual((code, res["verdict"], res["reason"]), (2, "invalid", reason))

    def test_documented_example_and_cli_options(self) -> None:
        doc = (ROOT / "docs" / "junit-evidence.md").read_text(encoding="utf-8")
        match = re.search(r"```xml\n(.*?)\n```", doc, re.DOTALL)
        self.assertIsNotNone(match)
        assert match is not None
        xml_bytes = match.group(1).encode("utf-8")
        counts, all_ids, passed_ids = parse_junit(xml_bytes)
        self.assertEqual(counts, {"total": 2, "passed": 1, "failed": 0, "skipped": 1, "errors": 0})
        self.assertEqual(len(all_ids), 2)
        self.assertEqual(passed_ids, ["shipping.rates.test_standard"])

        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "report.xml"
            ids_path = Path(tmp) / "ids.json"
            snap_path = Path(tmp) / "snap.json"
            xml_path.write_bytes(xml_bytes)
            ids_path.write_text(json.dumps(["shipping.rates.test_standard"]), encoding="utf-8")
            snap_path.write_text(json.dumps(SNAP_A), encoding="utf-8")

            code_cov, res_cov = _run_cli(
                "--junit", str(xml_path), "--recorded", str(snap_path), "--current", str(snap_path)
            )
            self.assertEqual((code_cov, res_cov["reason"]), (2, "coverage_gap"))

            code_ok, res_ok = _run_cli(
                "--junit",
                str(xml_path),
                "--recorded",
                str(snap_path),
                "--current",
                str(snap_path),
                "--requested-ids-file",
                str(ids_path),
            )
            self.assertEqual((code_ok, res_ok["reason"]), (0, "observed_pass"))

        code_usage, res_usage = _run_cli("--unknown")
        self.assertEqual((code_usage, res_usage["reason"]), (2, "usage"))

    def test_s7_xmlns_deep_nesting_large_suite_and_header_mismatch(self) -> None:
        snap_json = json.dumps(SNAP_A)

        # S7a: XML namespaces accepted.
        ns_xml = (
            b'<testsuites xmlns="https://example.invalid/junit">'
            b'<testsuite tests="1"><testcase classname="pkg" name="ok"/></testsuite>'
            b"</testsuites>"
        )
        code_ns, res_ns = _run_cli(
            "--junit", "-", "--recorded", snap_json, "--current", snap_json, stdin_bytes=ns_xml
        )
        self.assertEqual((code_ns, res_ns["verdict"], res_ns["reason"]), (0, "pass", "observed_pass"))

        # S7b: deeply nested suites rejected cleanly without RecursionError.
        deep_xml = b"<testsuite>" * 1200 + b"</testsuite>" * 1200
        code_deep, res_deep = _run_cli(
            "--junit", "-", "--recorded", snap_json, "--current", snap_json, stdin_bytes=deep_xml
        )
        self.assertEqual((code_deep, res_deep["verdict"], res_deep["reason"]), (2, "invalid", "invalid_junit"))

        # S7c: >1,000 passing cases still work with --requested-id.
        big_xml = (
            '<testsuite tests="1001">'
            + "".join(f'<testcase classname="pkg" name="t{i}"/>' for i in range(1001))
            + "</testsuite>"
        ).encode("utf-8")
        code_big, res_big = _run_cli(
            "--junit",
            "-",
            "--recorded",
            snap_json,
            "--current",
            snap_json,
            "--requested-id",
            "pkg.t0",
            stdin_bytes=big_xml,
        )
        self.assertEqual((code_big, res_big["verdict"], res_big["scope"]), (0, "pass", "requested"))

        # S7d: declared failure count must match case count or element count.
        mismatch_xml = (
            b'<testsuite tests="1" failures="2"><testcase classname="pkg" name="t1"><failure/></testcase></testsuite>'
        )
        code_mm, res_mm = _run_cli(
            "--junit",
            "-",
            "--recorded",
            snap_json,
            "--current",
            snap_json,
            "--exit-code",
            "1",
            stdin_bytes=mismatch_xml,
        )
        self.assertEqual((code_mm, res_mm["verdict"], res_mm["reason"]), (2, "invalid", "inconsistent_junit"))

    def test_a_pass_that_needed_a_retry_is_not_a_pass(self) -> None:
        flaky = '<testcase classname="ship" name="retried"><flakyFailure type="test failure">501</flakyFailure></testcase>'
        flaky_error = flaky.replace("flakyFailure", "flakyError")
        steady = '<testcase classname="ship" name="steady"/>'
        broken = '<testcase classname="ship" name="broken"><failure/></testcase>'

        def verdict(cases: str, head: str, code: int = 0, ids: list[str] | None = None) -> tuple[str, str]:
            result = evaluate_junit(
                f"<testsuite {head}>{cases}</testsuite>".encode(),
                recorded=SNAP_A, current=SNAP_A, exit_code=code, requested_ids=ids,
            )
            return result["verdict"], result["reason"]

        self.assertEqual(verdict(flaky + steady, 'tests="2" failures="0"'), ("inconclusive", "retried"))
        self.assertEqual(verdict(flaky_error + steady, 'tests="2" errors="0"'), ("inconclusive", "retried"))
        self.assertEqual(verdict(flaky + steady, 'tests="2"', ids=["ship.retried"]), ("inconclusive", "retried"))
        self.assertEqual(verdict(flaky + steady, 'tests="2"', ids=["ship.steady"]), ("pass", "observed_pass"))
        self.assertEqual(verdict(flaky + broken, 'tests="2" failures="1"', code=100), ("fail", "test_failure"))

    def test_a_case_that_the_runner_marks_as_not_run_is_not_a_pass(self) -> None:
        # GoogleTest and Abseil list a disabled test without a <skipped> element, and with skipped="0" in the header.
        for mark in ('status="notrun" result="suppressed"', 'status="notrun"', 'status="Disabled"', 'result="skipped"'):
            xml = (
                '<testsuites tests="2" failures="0" disabled="1" skipped="0" errors="0">'
                '<testsuite name="Ship" tests="2" failures="0" disabled="1" skipped="0" errors="0">'
                '<testcase classname="Ship" name="rate" status="run" result="completed"/>'
                f'<testcase classname="Ship" name="DISABLED_rate" {mark}/></testsuite></testsuites>'
            ).encode()
            for request, verdict in ((None, "coverage_gap"), (["Ship.DISABLED_rate"], "coverage_gap"), (["Ship.rate"], "observed_pass")):
                with self.subTest(mark=mark, request=request):
                    result = evaluate_junit(xml, recorded=SNAP_A, current=SNAP_A, exit_code=0, requested_ids=request)
                    self.assertEqual((result["reason"], result["counts"]["skipped"]), (verdict, 1))

    def test_a_second_report_gives_no_pass(self) -> None:
        snap = json.dumps(SNAP_A)
        xml = b'<testsuite tests="1"><testcase classname="a" name="b"/></testsuite>'
        common = ("--recorded", snap, "--current", snap, "--junit", "-")
        for extra, code, verdict, reason in [
            (("--exit-code", "0"), 0, "pass", "observed_pass"),
            (("--exit-code", "0", "--junit", "-"), 2, "invalid", "usage"),
        ]:
            with self.subTest(extra):
                exit_code, result = _run_cli(*common, *extra, stdin_bytes=xml)
                self.assertEqual((exit_code, result["verdict"], result["reason"]), (code, verdict, reason))
