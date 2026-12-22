"""End-to-end tests for the local read-only PR structural advisor."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools.pr_guard import _CREDENTIAL_RULES, GuardError, analyze_repo, validate_git_ref, verify_receipt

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

    def test_top_level_folders_named_a_and_b_keep_their_name(self) -> None:
        self.git("checkout", "-qb", "feat-folders")
        for folder in ("a", "b", "c"):
            (self.cwd / folder).mkdir()
            (self.cwd / folder / "m.py").write_text("X = 1\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("three folders")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual(code, 0)
        self.assertEqual(payload["paths"], ["a/m.py", "b/m.py", "c/m.py"])
        self.assertEqual(payload["modules_touched"], ["a", "b", "c"])
        checks = {item["name"]: item["status"] for item in payload["checks"]}
        self.assertEqual(checks["module-blast-radius"], "WARN")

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

    def test_added_lines_that_look_like_file_headers_are_still_scanned(self) -> None:
        self.git("checkout", "-qb", "feat-lookalike")
        synthetic = "sk" + "-proj-" + ("A" * 24)
        (self.cwd / "notes.txt").write_text(
            f"++ {synthetic}\nplain\npage\f{synthetic}\n", encoding="utf-8"
        )
        self.git("add", ".")
        self.commit("lookalike")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual((code, payload["status"]), (1, "BLOCKED"))
        self.assertEqual(payload["secret_alert_counts"].get("api-key-sk"), 2)
        self.assertEqual(
            [(f["file"], f["line"]) for f in payload["secret_alerts"]],
            [("notes.txt", 1), ("notes.txt", 3)],
        )

    def test_git_settings_do_not_change_what_is_scanned(self) -> None:
        (self.cwd / "keep.py").write_text(
            "import pathlib, sys\n"
            "text = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')\n"
            "print('\\n'.join(line for line in text.splitlines() if 'sk-' not in line))\n",
            encoding="utf-8",
        )
        (self.cwd / ".gitattributes").write_text("*.py diff=short\n", encoding="utf-8")
        lines = [f"a{n} = {n}" for n in range(12)]
        lines[6:6] = ["", ""]
        target = self.cwd / "src" / "alpha" / "mod.py"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("base with blank lines")
        self.git("checkout", "-qb", "feat-settings")
        # A program that shortens the text, prefixes for Git 2.45 or later, blank lines without their space.
        self.git("config", "diff.short.textconv", f'"{Path(sys.executable).as_posix()}" -I keep.py')
        self.git("config", "diff.srcPrefix", "old/")
        self.git("config", "diff.dstPrefix", "new/")
        self.git("config", "diff.suppressBlankEmpty", "true")
        lines[4] = "a4 = 40"
        lines[9] = 'KEY = "' + "sk" + "-proj-" + ("A" * 24) + '"'
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("key below blank lines")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual((code, payload["status"]), (1, "BLOCKED"))
        self.assertEqual(
            [(f["file"], f["line"]) for f in payload["secret_alerts"]], [("src/alpha/mod.py", 10)]
        )

    @unittest.skipIf(os.name == "nt", "Windows does not allow this file name")
    def test_a_quoted_file_name_is_reported_as_it_is(self) -> None:
        self.git("checkout", "-qb", "feat-quotes")
        synthetic = "sk" + "-proj-" + ("A" * 24)
        (self.cwd / 'say "caf\u00e9"\t1').mkdir()
        for name in ("key.py", ".env"):
            (self.cwd / 'say "caf\u00e9"\t1' / name).write_text(f'K = "{synthetic}"\n', encoding="utf-8")
        self.git("add", ".")
        self.commit("quoted names")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual(code, 1)
        self.assertEqual(
            sorted((f["rule"], f["file"]) for f in payload["secret_alerts"]),
            [("api-key-sk", 'say "caf\u00e9"\t1/key.py'), ("sensitive-file", 'say "caf\u00e9"\t1/.env')],
        )

    def test_a_long_line_of_database_addresses_is_scanned_quickly(self) -> None:
        rule = dict(_CREDENTIAL_RULES)["db-uri-password"]
        self.assertTrue(rule.search(f"postgres://app:{'x' * 1500}@db/app"))
        started = time.monotonic()
        self.assertIsNone(rule.search("redis://a:" * 20_000))
        self.assertLess(time.monotonic() - started, 8)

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
