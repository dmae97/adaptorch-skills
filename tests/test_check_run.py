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

    def test_change_refuses_a_pass(self):
        self.check(2, "stale", "sample.Example.test_stale")
        (self.cwd / "new.txt").write_text("new")
        self.check(2, "untracked", "sample.Example.test_good")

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
