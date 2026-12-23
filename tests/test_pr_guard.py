"""End-to-end tests for the local read-only PR structural advisor."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.pr_guard import GuardError, analyze_repo, validate_git_ref, verify_receipt

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "pr_guard.py"


class PrGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.git("init", "-q", "-b", "main")
        (self.cwd / "src" / "alpha").mkdir(parents=True)
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 1\n", encoding="utf-8")
        (self.cwd / "tests").mkdir()
        (self.cwd / "tests" / "test_mod.py").write_text(
            "def test_ok():\n    assert True\n    assert 1 == 1\n    assert 2 == 2\n",
            encoding="utf-8",
        )
        self.git("add", ".")
        self.commit("base")

    def git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=self.cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return proc.stdout.strip()

    def commit(self, msg: str) -> str:
        self.git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            msg,
        )
        return self.git("rev-parse", "HEAD")

    def test_clean_small_pr_and_receipt_integrity(self) -> None:
        self.git("checkout", "-qb", "feat")
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 2\n", encoding="utf-8")
        (self.cwd / "tests" / "test_mod.py").write_text(
            "def test_ok():\n    assert True\n    assert 1 == 1\n    assert 2 == 2\n    assert 3 == 3\n",
            encoding="utf-8",
        )
        self.git("add", ".")
        self.commit("small edit")

        payload, code = analyze_repo(self.cwd, base_ref="main")
        self.assertEqual(code, 0)
        self.assertEqual((payload["topology"], payload["risk"]), ("SINGLE_PASS", "LOW"))
        self.assertTrue(verify_receipt(payload))
        self.assertNotIn("paths", payload)
        self.assertNotIn("src/alpha/mod.py", json.dumps(payload))

        with_paths, _ = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertIn("src/alpha/mod.py", with_paths["paths"])
        self.assertTrue(verify_receipt(with_paths))

        tampered = dict(payload)
        tampered["status"] = "BLOCKED"
        self.assertFalse(verify_receipt(tampered))

    def test_zero_test_ci_multimodule_and_test_deletion(self) -> None:
        self.git("checkout", "-qb", "feat-warn")
        for mod in ("alpha", "beta", "gamma"):
            path = self.cwd / "src" / mod
            path.mkdir(parents=True, exist_ok=True)
            (path / "file.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        wf = self.cwd / ".github" / "workflows"
        wf.mkdir(parents=True)
        (wf / "ci.yml").write_text("name: ci\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("multi")

        payload, code = analyze_repo(self.cwd, base_ref="main")
        self.assertEqual(code, 0)
        self.assertEqual(payload["topology"], "PARALLEL_MODULE_SPLIT")
        self.assertEqual(payload["risk"], "HIGH")
        checks = {item["name"]: item["status"] for item in payload["checks"]}
        self.assertEqual(checks["test-coverage-touch"], "WARN")
        self.assertEqual(checks["ci-workflow-touch"], "WARN")
        self.assertEqual(checks["module-blast-radius"], "WARN")

        blocked, bcode = analyze_repo(self.cwd, base_ref="main", fail_on_zero_tests=True)
        self.assertEqual((bcode, blocked["risk"]), (1, "BLOCKED"))

        # Test net deletion warning alongside source additions.
        self.git("checkout", "-qb", "feat-del", "main")
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
        (self.cwd / "tests" / "test_mod.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("delete tests")
        del_payload, del_code = analyze_repo(self.cwd, base_ref="main")
        self.assertEqual(del_code, 0)
        self.assertGreater(del_payload["counts"]["test_net_deletions"], 0)
        del_checks = {item["name"]: item["status"] for item in del_payload["checks"]}
        self.assertEqual(del_checks["test-coverage-touch"], "WARN")

    def test_secret_detection_redaction_and_sensitive_file(self) -> None:
        self.git("checkout", "-qb", "feat-secret")
        synthetic = "sk" + "-proj-" + ("A" * 24)
        (self.cwd / "src" / "alpha" / "mod.py").write_text(
            f'TOKEN = "{synthetic}"\n', encoding="utf-8"
        )
        (self.cwd / ".env").write_text("DUMMY=1\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("secret")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual((code, payload["status"]), (1, "BLOCKED"))
        self.assertNotIn(synthetic, json.dumps(payload))
        self.assertEqual(payload["secret_alert_counts"].get("api-key-sk"), 1)
        self.assertEqual(payload["secret_alert_counts"].get("sensitive-file"), 1)
        self.assertTrue(verify_receipt(payload))

        warn_only, warn_code = analyze_repo(self.cwd, base_ref="main", fail_on_secrets=False)
        self.assertEqual((warn_code, warn_only["risk"]), (0, "HIGH"))

    def test_evidence_matching_and_stale_head(self) -> None:
        self.git("checkout", "-qb", "feat-ev")
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 9\n", encoding="utf-8")
        self.git("add", ".")
        head = self.commit("ev commit")

        obs_ok = {
            "recorded": {"revision": head, "diff_sha256": "b" * 64},
            "current": {"revision": head, "diff_sha256": "b" * 64},
            "runner": "completed",
            "exit_code": 0,
            "counts": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "errors": 0},
        }
        obs_stale = {
            **obs_ok,
            "recorded": {"revision": "e" * 40, "diff_sha256": "b" * 64},
            "current": {"revision": "e" * 40, "diff_sha256": "b" * 64},
        }
        obs_fail = {
            **obs_ok,
            "exit_code": 1,
            "counts": {"total": 1, "passed": 0, "failed": 1, "skipped": 0, "errors": 0},
        }
        ev_file = self.cwd.parent / f"ev-{os.getpid()}.json"
        self.addCleanup(lambda: ev_file.unlink(missing_ok=True))

        ev_file.write_text(json.dumps(obs_ok), encoding="utf-8")
        ok_res, ok_code = analyze_repo(self.cwd, base_ref="main", evidence_path=str(ev_file))
        self.assertEqual(ok_code, 0)
        self.assertEqual(ok_res["summary"]["execution_evidence"]["status"], "PASS")

        ev_file.write_text(json.dumps(obs_stale), encoding="utf-8")
        st_res, _ = analyze_repo(self.cwd, base_ref="main", evidence_path=str(ev_file))
        self.assertEqual(st_res["summary"]["execution_evidence"]["reason"], "stale")
        self.assertEqual(st_res["summary"]["execution_evidence"]["status"], "WARN")

        ev_file.write_text(json.dumps(obs_fail), encoding="utf-8")
        fl_res, fl_code = analyze_repo(self.cwd, base_ref="main", evidence_path=str(ev_file))
        self.assertEqual((fl_code, fl_res["risk"]), (1, "BLOCKED"))

    def test_ref_validation_and_cli_working_tree(self) -> None:
        for bad in ("", "--option", "a..b", "HEAD@{1}", "bad ref"):
            with self.assertRaises(GuardError):
                validate_git_ref(bad)
        (self.cwd / "untracked.txt").write_text("hi\n", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--repo", str(self.cwd), "--working-tree"],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        parsed = json.loads(proc.stdout)
        self.assertEqual(parsed["counts"]["untracked_files"], 1)
        checks = {item["name"]: item["status"] for item in parsed["checks"]}
        self.assertEqual(checks["diff-integrity"], "WARN")

    def test_s6_single_commit_repo_and_dirty_working_tree_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rp = Path(td)
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=rp, env=self.env, check=True)
            (rp / "src").mkdir()
            syn = "sk" + "-proj-" + ("Z" * 24)
            (rp / "src" / "app.py").write_text(f'K = "{syn}"\n', encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=rp, env=self.env, check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Example",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-qm",
                    "init",
                ],
                cwd=rp,
                env=self.env,
                check=True,
            )
            head = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=rp, env=self.env, text=True
            ).strip()
            p6a, c6a = analyze_repo(rp)
            self.assertEqual(c6a, 1)
            self.assertEqual(p6a["base_ref"], "<empty-tree>")
            self.assertEqual(p6a["counts"]["changed_files"], 1)
            self.assertEqual(p6a["counts"]["secret_alerts"], 1)

            (rp / "src" / "app.py").write_text('K = "dirty"\n', encoding="utf-8")
            ev = rp / "ev.json"
            ev.write_text(
                json.dumps(
                    {
                        "recorded": {"revision": head, "diff_sha256": "b" * 64},
                        "current": {"revision": head, "diff_sha256": "b" * 64},
                        "runner": "completed",
                        "exit_code": 0,
                        "counts": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "errors": 0},
                    }
                ),
                encoding="utf-8",
            )
            p6b, _ = analyze_repo(rp, working_tree=True, evidence_path=str(ev))
            self.assertEqual(p6b["summary"]["execution_evidence"]["status"], "WARN")
            self.assertEqual(p6b["summary"]["execution_evidence"]["reason"], "stale")
            self.assertIs(p6b["summary"]["execution_evidence"]["snapshot_match"], False)

    def test_s11_ci_hazards_and_entropy_secrets(self) -> None:
        self.git("checkout", "-qb", "feat-s11")
        wf = self.cwd / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        (wf / "ci.yml").write_text(
            "name: ci\n"
            "on: pull_request_target\n"
            "permissions:\n"
            "  contents: write\n"
            "jobs:\n"
            "  b:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262\n"
            "        with:\n"
            "          ref: ${{ github.event.pull_request.head.sha }}\n"
            "      - run: ${{ github.event.pull_request.title }}\n",
            encoding="utf-8",
        )
        (self.cwd / "src" / "alpha" / "cfg.yml").write_text(
            'API_SECRET: Xq9!mK2#pL8@vR4$wT7&yZ1*nB5\n'
            'AWS_SECRET_ACCESS_KEY: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYz9Ab8Cd1"\n',
            encoding="utf-8",
        )
        self.git("add", ".")
        self.commit("s11")
        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual(code, 1)
        self.assertEqual(payload["counts"]["secret_alerts"], 2)
        self.assertGreaterEqual(payload["counts"]["ci_hazards"], 4)
        self.assertIn("workflow-script-injection", payload["ci_hazard_counts"])
        self.assertIn("workflow-broad-write-permission", payload["ci_hazard_counts"])
        self.assertIn("workflow-pr-target-head-checkout", payload["ci_hazard_counts"])
        self.assertTrue(verify_receipt(payload))
