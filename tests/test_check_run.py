"""End-to-end tests use a temporary repository, never the caller's Git index."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "tools" / "check_run.py"
PROJECT = """import time, unittest, os
from pathlib import Path

class Example(unittest.TestCase):
    def test_good(self):
        print("private_marker")
        self.assertEqual(1, 1)

    def test_bad(self):
        self.fail("private_marker")

    def test_skip(self):
        self.skipTest("private_marker")

    def test_stale(self):
        Path("data.txt").write_text("changed")

    def test_slow(self):
        time.sleep(5)

    def test_lost(self):
        os._exit(0)

    def test_subtests_fail(self):
        for i in range(2):
            with self.subTest(i=i):
                self.assertEqual(i, 99)

class ClassSkip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest("private_marker")

    def test_a(self):
        self.assertEqual(1, 1)

    def test_b(self):
        self.assertEqual(1, 1)

class ClassError(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise RuntimeError("private_marker")

    def test_a(self):
        self.assertEqual(1, 1)

class TearDownError(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(1, 1)

    def tearDown(self):
        raise RuntimeError("private_marker")

class Empty(unittest.TestCase):
    pass
"""


class TestCheckRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.git("init", "-q")
        (self.cwd / "sample.py").write_text(PROJECT, encoding="utf-8")
        (self.cwd / "data.txt").write_text("initial")
        (self.cwd / "pkg").mkdir()
        (self.cwd / "pkg" / "item.txt").write_text("item")
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )

    def git(self, *args):
        subprocess.run(
            ["git", *args],
            env=self.env,
            cwd=self.cwd,
            capture_output=True,
            check=True,
            timeout=10,
        )

    def check(self, expected_exit, reason, *args):
        run = subprocess.run(
            [sys.executable, str(RUNNER), *args],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(run.stderr, "")
        self.assertNotIn("private_marker", run.stdout)
        self.assertNotIn("sample", run.stdout)
        self.assertNotIn(str(self.cwd), run.stdout)
        value = json.loads(run.stdout)
        self.assertEqual(
            (run.returncode, value["reason"]), (expected_exit, reason), value
        )
        return value

    def test_real_results(self):
        path = self.cwd / "data.txt"
        path.write_text("staged")
        self.git("add", "data.txt")
        path.write_text("unstaged")
        result = self.check(0, "observed_pass", "sample.Example.test_good")
        self.assertEqual(result["counts"]["passed"], 1)
        self.check(1, "test_failure", "sample.Example.test_bad")
        self.check(2, "all_skipped", "sample.Example.test_skip")
        self.check(
            2, "coverage_gap", "sample.Example.test_good", "sample.Example.test_skip"
        )
        self.check(2, "no_tests", "sample.Empty")
        self.check(2, "error", "sample.Empty", "sample.Example.test_good")

    def test_subtest_and_fixture_accounting(self):
        failed = self.check(1, "test_failure", "sample.Example.test_subtests_fail")
        self.assertEqual(failed["counts"], {"total": 1, "passed": 0, "failed": 1, "skipped": 0, "errors": 0})
        skipped = self.check(2, "all_skipped", "sample.ClassSkip")
        self.assertEqual(skipped["counts"], {"total": 2, "passed": 0, "failed": 0, "skipped": 2, "errors": 0})
        mixed = self.check(2, "coverage_gap", "sample.ClassSkip", "sample.Example.test_good")
        self.assertEqual(mixed["counts"], {"total": 3, "passed": 1, "failed": 0, "skipped": 2, "errors": 0})
        self.check(2, "runner_errors", "sample.ClassError")
        self.check(2, "runner_errors", "sample.TearDownError")

    def test_selector_deduplication_and_cli_flags(self):
        self.check(2, "duplicate_selector", "sample.Example.test_good", "sample.Example.test_good")
        self.check(2, "error", "sample.Example", "sample.Example.test_good")
        ordered = self.check(
            0, "observed_pass", "--timeout", "30", "--include-observation", "sample.Example.test_good"
        )
        self.assertIn("observation", ordered)
        eq_flag = self.check(0, "observed_pass", "--timeout=30", "sample.Example.test_good")
        self.assertEqual(eq_flag["verdict"], "pass")
        self.check(2, "usage", "--timeout", "10", "--timeout", "20", "sample.Example.test_good")
        self.check(2, "usage", "--snapshot-only", "sample.Example.test_good")
        snap_proc = subprocess.run(
            [sys.executable, str(RUNNER), "--snapshot-only"],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        snap = json.loads(snap_proc.stdout)
        self.assertEqual(set(snap), {"revision", "diff_sha256"})
        self.assertEqual(snap, ordered["observation"]["recorded"])
        abort_proc = subprocess.run(
            [sys.executable, str(RUNNER), "--timeout", "0", "sample.Example.test_good"],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(abort_proc.returncode, 2)
        parsed = json.loads(abort_proc.stdout)
        self.assertEqual(list(parsed.keys()), sorted(parsed.keys()))

    def test_change_refuses_a_pass(self):
        self.check(2, "stale", "sample.Example.test_stale")
        (self.cwd / "new.txt").write_text("new")
        self.check(2, "untracked", "sample.Example.test_good")

    def test_file_replacing_parent_dir_and_symlink_parent_blocked(self):
        import shutil

        # Ignore replacement entries so the test reaches the parent-dir/symlink guard.
        (self.cwd / ".gitignore").write_text("/pkg\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "ignore pkg",
        )
        shutil.rmtree(self.cwd / "pkg")
        (self.cwd / "pkg").write_text("not_a_dir")
        self.check(2, "unsupported_file", "sample.Example.test_good")
        (self.cwd / "pkg").unlink()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        (Path(outside.name) / "item.txt").write_text("item")
        os.symlink(outside.name, self.cwd / "pkg")
        self.check(2, "unsupported_file", "sample.Example.test_good")

    def test_replay_observation_and_stale_snapshot(self):
        normal = self.check(0, "observed_pass", "sample.Example.test_good")
        self.assertNotIn("observation", normal)
        observed = self.check(
            0, "observed_pass", "--include-observation", "sample.Example.test_good"
        )
        data = observed.pop("observation")
        self.assertEqual(data["recorded"], data["current"])
        self.assertEqual(normal, observed)
        replay = subprocess.run(
            [sys.executable, str(RUNNER.with_name("evidence.py")), "--input", "-"],
            cwd=self.cwd,
            env=self.env,
            input=json.dumps(data),
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertEqual(json.loads(replay.stdout), normal)
        changed = self.check(
            2, "stale", "--include-observation", "sample.Example.test_stale"
        )
        self.assertNotEqual(
            changed["observation"]["recorded"], changed["observation"]["current"]
        )

    def test_operational_errors(self):
        self.check(2, "runner_errors", "sample.Missing")
        self.check(2, "timeout", "--timeout", "1", "sample.Example.test_slow")
        self.check(2, "error", "sample.Example.test_lost")
        self.check(2, "usage", "sample.Example.test_good;echo")
        self.check(2, "usage", "--timeout", "0", "sample.Example.test_good")

    def test_unmerged_index_is_rejected(self):
        # Construct the conflict entirely inside this fixture with Git plumbing.
        oid = subprocess.check_output(
            ["git", "rev-parse", "HEAD:data.txt"],
            cwd=self.cwd,
            env=self.env,
            timeout=10,
            text=True,
        ).strip()
        self.git("update-index", "--force-remove", "data.txt")
        subprocess.run(
            ["git", "update-index", "--index-info"],
            cwd=self.cwd,
            env=self.env,
            input=f"100644 {oid} 2\tdata.txt\n".encode(),
            check=True,
            timeout=10,
        )
        self.check(2, "conflict", "sample.Example.test_good")
