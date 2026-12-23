"""Run via python -m unittest discover -s tests -p test_evidence.py."""

import itertools
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.evidence import MAX_BYTES, MAX_COUNT, MAX_IDS, evaluate

ROOT = Path(__file__).resolve().parents[1]


def counts(passed=1, failed=0, skipped=0, errors=0):
    return {
        "total": passed + failed + skipped + errors,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
    }


def observation(**updates):
    snapshot = {"revision": "a" * 40, "diff_sha256": "b" * 64}
    return {
        "recorded": snapshot.copy(),
        "current": snapshot.copy(),
        "runner": "completed",
        "exit_code": 0,
        "counts": counts(),
        **updates,
    }


def encode(data):
    return json.dumps(data).encode()


def cli(*args, raw=b""):
    run = subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools/evidence.py"), *args],
        input=raw,
        capture_output=True,
        check=False,
        timeout=15,
    )
    if run.stderr:
        raise AssertionError("Unexpected CLI diagnostics")
    return run.returncode, json.loads(run.stdout)


class EvidenceTests(unittest.TestCase):
    def test_reject_malformed_documents(self):
        for raw in (
            b"{}",
            b"[]",
            b"null",
            b"true",
            b"\xff",
            b"{} {}",
            b"[" * 3000 + b"]" * 3000,
            b'{"key":1,"key":2}',
            b'{"nested":{"k":0,"\\u006b":1}}',
            b"NaN",
            b"Infinity",
            b"1.0",
            b"1e4",
        ):
            with self.subTest(prefix=raw[:8]):
                self.assertEqual(evaluate(raw)["verdict"], "invalid")

    def test_exact_input_boundary(self):
        raw = encode(observation()).ljust(MAX_BYTES)
        self.assertEqual(evaluate(raw)["verdict"], "pass")
        self.assertEqual(evaluate(raw + b" ")["reason"], "too_large")

    def test_reject_invalid_counts(self):
        bad = [[], {}, counts(MAX_COUNT + 1), counts(-1), counts() | {"hidden": 0}]
        bad.extend(counts() | {"passed": x} for x in (0, True, "1", 1.0, None))
        for value in bad:
            self.assertEqual(
                evaluate(encode(observation(counts=value)))["verdict"], "invalid"
            )
        self.assertEqual(
            evaluate(encode(observation(counts=counts(MAX_COUNT))))["verdict"], "pass"
        )

    def test_exhaustive_small_observed_runs(self):
        for p, f, s, e, code in itertools.product(range(3), repeat=5):
            record = observation(counts=counts(p, f, s, e), exit_code=code)
            result = evaluate(encode(record))
            self.assertEqual(
                result["verdict"] == "pass", bool(p and not (f or s or e or code))
            )
            self.assertEqual(result["verdict"] == "fail", bool(f and code and not e))

    def test_snapshots(self):
        for key in ("diff_sha256", "revision"):
            for value in (None, 0, "A" * 64, "a" * 39, "0" * 64, "z" * 64):
                doc = observation()
                doc["current"][key] = value
                self.assertEqual(evaluate(encode(doc))["reason"], "invalid_snapshot")
            for record in (
                observation(),
                observation(counts=counts(0, 1), exit_code=1),
            ):
                record["current"][key] = "c" * 64
                self.assertEqual(evaluate(encode(record))["reason"], "stale")
        record = observation()
        for key in ("recorded", "current"):
            record[key]["revision"] = "a" * 64
        self.assertEqual(evaluate(encode(record))["verdict"], "pass")

    def test_conservative_runner_handling(self):
        for status in ("timeout", "error", "unavailable"):
            result = evaluate(
                encode(observation(runner=status, counts=None, exit_code=None))
            )
            self.assertEqual(result["verdict"], "environment_error")
            self.assertEqual(
                evaluate(encode(observation(runner=status)))["verdict"],
                "environment_error",
            )
        for change, reason in (
            ({"counts": None}, "missing_observation"),
            ({"exit_code": None}, "missing_observation"),
            ({"exit_code": 255}, "unexplained_exit"),
            ({"counts": counts(0)}, "no_tests"),
            ({"counts": counts(0, skipped=1)}, "all_skipped"),
            ({"counts": counts(0, failed=1)}, "contradictory_exit"),
            ({"counts": counts(1, errors=1)}, "runner_errors"),
        ):
            self.assertEqual(evaluate(encode(observation(**change)))["reason"], reason)

    def test_scope_subset_and_skips(self):
        record = observation(counts=counts(2, skipped=1))
        self.assertEqual(evaluate(encode(record))["reason"], "coverage_gap")
        record.update(requested_ids=["shipping"], passed_ids=["shipping", "billing"])
        result = evaluate(encode(record))
        self.assertEqual((result["verdict"], result["scope"]), ("pass", "requested"))
        record["requested_ids"] = ["shipping", "returns"]
        result = evaluate(encode(record))
        self.assertEqual(
            (result["reason"], result["missing_count"]), ("coverage_gap", 1)
        )
        self.assertNotIn("shipping", json.dumps(result))

    def test_a_run_with_thousands_of_passes_can_name_them_all(self):
        passed = [f"shipping.TestRates.test_the_rate_for_country_{n}" for n in range(5000)]
        record = observation(counts=counts(5000), requested_ids=passed[-1:], passed_ids=passed)
        self.assertEqual(evaluate(encode(record))["verdict"], "pass")
        record["requested_ids"] = ["shipping.other"]
        self.assertEqual(evaluate(encode(record))["reason"], "coverage_gap")

    def test_reject_ambiguous_fields(self):
        for change in (
            {"exit_code": False},
            {"exit_code": -1},
            {"exit_code": 256},
            {"runner": "passed"},
            {"runner": []},
            {"recorded": None},
            {"log": "not allowed"},
            {"passed_ids": ["x"]},
            {"requested_ids": ["x"]},
            {"requested_ids": ["x"], "passed_ids": []},
            {"requested_ids": [], "passed_ids": ["x"]},
            {"requested_ids": ["x", "x"], "passed_ids": ["x"]},
            {"requested_ids": ["x"], "passed_ids": ["x", "x"], "counts": counts(2)},
            {"requested_ids": ["x" * 129], "passed_ids": ["x"]},
            {"requested_ids": ["x"], "passed_ids": ["../x"]},
            {
                "requested_ids": [str(i) for i in range(MAX_IDS + 1)],
                "passed_ids": ["x"],
            },
        ):
            self.assertEqual(
                evaluate(encode(observation(**change)))["verdict"], "invalid"
            )

    def test_cli_documented_example(self):
        docs = (ROOT / "docs/evidence.md").read_text(encoding="utf-8")
        example = re.search(r"~~~json\n(.*?)\n~~~", docs, re.DOTALL)
        self.assertIsNotNone(example)
        raw = example.group(1).encode()
        result = cli("--input", "-", raw=raw)
        self.assertEqual((result[0], result[1]["reason"]), (0, "observed_pass"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private example.json"
            path.write_bytes(raw)
            self.assertEqual(cli("--input", str(path)), result)
            code, error = cli("--input", str(path) + ".missing")
            self.assertEqual((code, error["reason"]), (2, "read_error"))
        self.assertNotIn("private", json.dumps(error))

    def test_cli_failure_and_non_disclosure(self):
        raw = encode(observation(counts=counts(0, 1), exit_code=1))
        code, result = cli("--input", "-", raw=raw)
        self.assertEqual((code, result["reason"]), (1, "test_failure"))
        for data in (
            b"private",
            encode(observation(log="private")),
            b"x" * (MAX_BYTES + 1),
        ):
            code, result = cli("--input", "-", raw=data)
            self.assertEqual((code, result["verdict"]), (2, "invalid"))
            self.assertNotIn("private", json.dumps(result))
        self.assertEqual(
            cli("--input", "-", raw=encode(observation(counts=counts(0))))[0], 2
        )

    def test_utf8_bom_accepted(self):
        bom_raw = b"\xef\xbb\xbf" + encode(observation())
        self.assertEqual(evaluate(bom_raw)["verdict"], "pass")
