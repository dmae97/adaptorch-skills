"""Unit and CLI tests for the safe JUnit XML verification adapter."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.evidence import evaluate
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
            exit_code=0,
            requested_ids=["shipping.rates.test_standard"],
            include_observation=True,
        )
        self.assertEqual((ok["verdict"], ok["scope"]), ("pass", "requested"))
        self.assertIn("observation", ok)

        gap = evaluate_junit(
            xml,
            recorded=SNAP_A,
            current=SNAP_A,
            exit_code=0,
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

    def test_only_the_case_with_the_requested_name_meets_the_request(self) -> None:
        snap = json.dumps(SNAP_A)

        def verdict(names: tuple[str, ...], *request: str) -> tuple[int, object, object]:
            cases = "".join(f'<testcase classname="test_ship" name="{name}"/>' for name in names)
            code, result = _run_cli(
                "--junit", "-", "--recorded", snap, "--current", snap, "--exit-code", "0", *request,
                stdin_bytes=f"<testsuite>{cases}</testsuite>".encode(),
            )
            return code, result["verdict"], result["reason"]

        fee, discount = "test_\ubc30\uc1a1\ube44", "test_\ud560\uc778"
        passed, gap = (0, "pass", "observed_pass"), (2, "inconclusive", "coverage_gap")
        pairs = [(fee, discount), ("test_rate[+]", "test_rate[*]"), ("rate 1", "rate_1"), ("rate_1", "rate 1"),
                 ("rate", "rate "), ("n" * 200 + "a", "n" * 200 + "b")]
        for wanted, other in pairs:
            with self.subTest(wanted=wanted, other=other):
                request = ("--requested-id", f"test_ship.{wanted}")
                self.assertEqual(verdict((wanted, other), *request), passed)
                self.assertEqual(verdict((wanted,), *request), passed)
                self.assertEqual(verdict((other,), *request), gap)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ids.txt"
            path.write_text(f"test_ship.{fee}\ntest_ship.test_rate[+]\n", encoding="utf-8")
            self.assertEqual(verdict((fee, "test_rate[+]", discount), "--requested-ids-file", str(path)), passed)
            self.assertEqual(verdict((fee, "test_rate[*]", discount), "--requested-ids-file", str(path)), gap)
        self.assertEqual(verdict((fee,), "--requested-id", ""), (2, "invalid", "invalid_ids"))
        self.assertEqual(verdict((fee,), "--requested-id", "a b", "--requested-id", "a b"), (2, "invalid", "duplicate_id"))

    def test_the_names_in_the_guide_can_be_requested_as_the_report_has_them(self) -> None:
        guide = (ROOT / "docs" / "junit-evidence.md").read_text(encoding="utf-8")
        for classname, name in (("example.com/ship", "TestTable/standard"), ("test/ship.test.ts", "rates > standard"), ("test_ship", "test_\ubc30\uc1a1\ube44")):
            with self.subTest(name):
                self.assertIn(f"`{classname}.{name}`", guide)
                xml = f'<testsuite><testcase classname="{classname}" name="{name.replace(">", "&gt;")}"/></testsuite>'.encode()
                snap = json.dumps(SNAP_A)
                common = ("--junit", "-", "--recorded", snap, "--current", snap, "--exit-code", "0")
                code, result = _run_cli(*common, "--requested-id", f"{classname}.{name}", "--include-observation", stdin_bytes=xml)
                self.assertEqual((code, result["scope"]), (0, "requested"))
                # The ID in the observation names the same case.
                _, ids, _ = parse_junit(xml)
                self.assertEqual(result["observation"]["requested_ids"], ids)
                self.assertRegex(ids[0], r"^[a-z][A-Za-z_.]*_[0-9a-f]{12}$")
                self.assertEqual(_run_cli(*common, "--requested-id", ids[0], stdin_bytes=xml)[0], 0)

    def test_a_name_that_the_report_lists_twice_cannot_be_requested(self) -> None:
        cases = (
            '<testcase classname="ops" name="total"/><testcase classname="ops" name="rate"/>'
            '<testcase classname="ops" name="rate"/><testcase classname="ops" name="rate"/>'
        )
        xml = f"<testsuite>{cases}</testsuite>".encode()
        with self.assertRaisesRegex(ValueError, "duplicate_id"):
            evaluate_junit(xml, recorded=SNAP_A, current=SNAP_A, exit_code=0, requested_ids=["ops.rate"])
        for request, reason in ((["ops.total"], "observed_pass"), (["ops.rate:1"], "coverage_gap")):
            with self.subTest(request):
                result = evaluate_junit(
                    xml, recorded=SNAP_A, current=SNAP_A, exit_code=0, requested_ids=request, include_observation=True
                )
                self.assertEqual((result["reason"], result["counts"]["passed"]), (reason, 4))
                again = evaluate(json.dumps(result["observation"]).encode())
                self.assertEqual((again["verdict"], again["reason"]), (result["verdict"], reason))

    def test_a_large_report_can_be_checked_for_one_case(self) -> None:
        cases = "".join(f'<testcase classname="ship.TestRates" name="test_the_rate_for_country_{n:04}"/>' for n in range(1500))
        for request, verdict in (("ship.TestRates.test_the_rate_for_country_0007", "pass"), ("ship.other", "inconclusive")):
            with self.subTest(request):
                result = evaluate_junit(
                    f"<testsuite>{cases}</testsuite>".encode(), recorded=SNAP_A, current=SNAP_A, exit_code=0,
                    requested_ids=[request], include_observation=True,
                )
                self.assertEqual((result["verdict"], result["counts"]["total"]), (verdict, 1500))
                # The other tools read this observation again.
                self.assertEqual(evaluate(json.dumps(result["observation"]).encode())["verdict"], verdict)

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

    def test_a_missing_exit_code_or_a_second_report_gives_no_pass(self) -> None:
        snap = json.dumps(SNAP_A)
        xml = b'<testsuite tests="1"><testcase classname="a" name="b"/></testsuite>'
        common = ("--recorded", snap, "--current", snap, "--junit", "-")
        for extra, code, verdict, reason in [
            (("--exit-code", "0"), 0, "pass", "observed_pass"),
            ((), 2, "inconclusive", "missing_observation"),
            (("--exit-code", "0", "--junit", "-"), 2, "invalid", "usage"),
        ]:
            with self.subTest(extra):
                exit_code, result = _run_cli(*common, *extra, stdin_bytes=xml)
                self.assertEqual((exit_code, result["verdict"], result["reason"]), (code, verdict, reason))

    def test_odd_numbers_and_deep_nesting_are_invalid_input(self) -> None:
        snap = json.dumps(SNAP_A)
        case = '<testcase classname="a" name="b"/>'
        deep = "<testsuite>" * 5000 + case + "</testsuite>" * 5000
        for xml, code, reason in [
            (f'<testsuite tests="{"9" * 5000}">{case}</testsuite>', "0", "inconsistent_junit"),
            (deep, "0", "invalid_junit"),
            (f'<testsuite tests="1">{case}</testsuite>', "9" * 5000, "invalid_exit"),
        ]:
            with self.subTest(reason=reason):
                exit_code, result = _run_cli(
                    "--junit", "-", "--recorded", snap, "--current", snap, "--exit-code", code, stdin_bytes=xml.encode()
                )
                self.assertEqual((exit_code, result["verdict"], result["reason"]), (2, "invalid", reason))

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
                "--junit", str(xml_path), "--recorded", str(snap_path), "--current", str(snap_path), "--exit-code", "0"
            )
            self.assertEqual((code_cov, res_cov["reason"]), (2, "coverage_gap"))

            code_ok, res_ok = _run_cli(
                "--junit",
                str(xml_path),
                "--recorded",
                str(snap_path),
                "--current",
                str(snap_path),
                "--exit-code",
                "0",
                "--requested-ids-file",
                str(ids_path),
            )
            self.assertEqual((code_ok, res_ok["reason"]), (0, "observed_pass"))

        code_usage, res_usage = _run_cli("--unknown")
        self.assertEqual((code_usage, res_usage["reason"]), (2, "usage"))

    def test_documented_flows_keep_the_exit_code_and_a_clean_checkout(self) -> None:
        # After the second snapshot, `$?` is the snapshot's own status, so a failed run reads as 0.
        documents = [*sorted(ROOT.glob("skills/*/SKILL.md")), *sorted(ROOT.glob("docs/*.md"))]
        flows = {path: text for path in documents if "--exit-code" in (text := path.read_text("utf-8"))}
        self.assertIn(ROOT / "skills" / "adaptorch-verify" / "SKILL.md", flows)
        for path, text in flows.items():
            with self.subTest(document=path.relative_to(ROOT).as_posix()):
                self.assertNotRegex(text, r"--exit-code[ =]+[\"']?\$\?")
                # A report or snapshot inside the checkout is untracked, and that blocks the snapshot.
                block = next(b for b in re.findall(r"```sh\n(.*?)```", text, re.DOTALL) if "--exit-code" in b)
                paths = re.findall(r"(?:--junit(?:xml)?|--recorded|--current|>)[ =]+(\S+)", block)
                self.assertEqual(len(paths), 6)
                self.assertEqual([path for path in paths if not path.startswith('"$OUT/')], [])
