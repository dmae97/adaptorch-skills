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

from tools.pr_guard import (
    _CREDENTIAL_RULES,
    GuardError,
    _is_secret_filename,
    analyze_repo,
    validate_git_ref,
    verify_receipt,
)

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

        # Django creates shop/tests.py. A small npm package has test.js next to index.js.
        self.git("checkout", "-qb", "feat-names", "main")
        # The page of an app about exams, and a command that runs tests, are source.
        for name in ("shop/models.py", "shop/tests.py", "index.js", "test.js", "contest.js", "latest.py", "exams/Test.js", "commands/test.py"):
            (self.cwd / name).parent.mkdir(exist_ok=True)
            (self.cwd / name).write_text("A = 1\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("tests next to the code")
        named, code = analyze_repo(self.cwd, base_ref="main", fail_on_zero_tests=True)
        self.assertEqual((code, named["counts"]["test_files"]), (0, 2))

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
        self.git("config", "diff.renames", "false")
        self.git("mv", "tests/test_mod.py", "tests/test_moved.py")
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
        # A moved file counts under both names, and its old lines count as removed.
        self.assertEqual(payload["paths"], ["src/alpha/mod.py", "tests/test_mod.py", "tests/test_moved.py"])
        self.assertEqual((payload["counts"]["additions"], payload["counts"]["deletions"]), (2, 6))

    def test_a_key_in_a_copied_file_is_found_whatever_the_git_settings_are(self) -> None:
        key = "ghp" + "_" + "a1B2" * 9
        text = "".join(f"line {n}\n" for n in range(40)) + f"{key}\n"
        (self.cwd / "a.txt").write_text(text, encoding="utf-8")
        self.git("add", ".")
        self.commit("a key")
        (self.cwd / "b.txt").write_text(text, encoding="utf-8")
        (self.cwd / "a.txt").write_text(text + "one more\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("copy the file")
        self.git("config", "diff.renames", "copies")
        payload, code = analyze_repo(self.cwd, include_paths=True)
        self.assertEqual((code, [item["file"] for item in payload["secret_alerts"]]), (1, ["b.txt"]))

    def test_moved_files_count_the_same_whatever_the_rename_limit_is(self) -> None:
        key = "ghp" + "_" + "a1B2" * 9
        for name in ("one", "two"):
            (self.cwd / f"{name}.txt").write_text(f"{key}\n" + f"{name}\n" * 40, encoding="utf-8")
        self.git("add", ".")
        self.commit("two files with an old key")
        for name in ("one", "two"):
            self.git("mv", f"{name}.txt", f"{name}_moved.txt")
            with (self.cwd / f"{name}_moved.txt").open("a", encoding="utf-8") as file:
                file.write("one more\n")
        self.git("add", ".")
        self.commit("move both and add a line")
        expected, code = analyze_repo(self.cwd)
        self.assertEqual((code, expected["counts"]["additions"], expected["counts"]["deletions"]), (0, 2, 82))
        self.git("config", "diff.renameLimit", "1")
        payload, code = analyze_repo(self.cwd)
        self.assertEqual((code, payload["counts"]), (0, expected["counts"]))

    def test_a_submodule_counts_the_same_whatever_the_git_settings_are(self) -> None:
        def link(commit: str) -> None:  # an entry without a checked-out submodule
            self.git("update-index", "--add", "--cacheinfo", f"160000,{commit * 40},vendor/lib")

        link("1")
        self.commit("a submodule")
        self.git("checkout", "-qb", "feat-submodule")
        link("2")
        self.commit("update the submodule")
        expected = analyze_repo(self.cwd, base_ref="main")
        self.assertEqual(expected[0]["counts"]["submodule_files"], 1)
        for value in ("log", "diff"):
            with self.subTest(value):
                self.git("config", "diff.submodule", value)
                self.assertEqual(analyze_repo(self.cwd, base_ref="main"), expected)

    def test_white_space_or_quotes_around_a_secret_name_do_not_hide_it(self) -> None:
        # On Linux a shell script with Windows line ends writes ".env\r".
        for name in (
            ".env\r", ".env ", " .env", ".env\u00a0", '".env"', "a/ .env", "deploy/id_rsa ", "prod.pem\r",
            "'.env'", 'config/".env"', "config/'.npmrc'",
        ):
            with self.subTest(name):
                self.assertTrue(_is_secret_filename(name))
        self.assertFalse(_is_secret_filename(".env.example "))

    def test_a_secret_file_that_gets_a_harmless_name_is_still_reported(self) -> None:
        (self.cwd / ".env").write_text("NAME=value\n" * 5, encoding="utf-8")
        self.git("add", ".")
        self.commit("a leaked file")
        self.git("checkout", "-qb", "feat-rename")
        self.git("mv", ".env", ".env.example")
        self.commit("rename it")
        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual((code, payload["paths"]), (1, [".env", ".env.example"]))
        self.assertEqual([(f["rule"], f["file"]) for f in payload["secret_alerts"]], [("sensitive-file", ".env")])

    def test_a_test_file_that_gets_another_name_counts_as_removed(self) -> None:
        tests = "def test_a():\n    assert 1\n" * 6
        for old, new in (
            ("src/pay/test_pay.py", "src/pay/_test_pay.py"),
            ("src/pay/test_pay.py", "src/pay/test_pay.py.off"),
            ("src/pay/test_pay.py", "src/pay/pay_checks.py"),
            ("web/cart.test.ts", "web/cart.tst.ts"),
            ("tests/test_pay.py", "disabled/test_pay.txt"),
        ):
            with self.subTest(new):
                self.git("checkout", "-q", "-B", "topic", "main")
                for folder in (Path(old).parent, Path(new).parent):
                    (self.cwd / folder).mkdir(parents=True, exist_ok=True)
                (self.cwd / old).write_text(tests, encoding="utf-8")
                self.git("add", ".")
                base = self.commit("tests")
                self.git("mv", old, new)
                (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 2\n", encoding="utf-8")
                self.git("add", ".")
                self.commit("switch the tests off")
                payload, _ = analyze_repo(self.cwd, base_ref=base)
                row = next(item for item in payload["checks"] if item["name"] == "test-coverage-touch")
                self.assertEqual((row["status"], payload["counts"]["test_net_deletions"]), ("WARN", 12))

    def test_a_key_that_only_the_staged_version_holds_is_reported(self) -> None:
        key = "ghp" + "_" + "a1B2" * 9
        mod = self.cwd / "src" / "alpha" / "mod.py"
        mod.write_text(f"x = 1\nK = '{key}'\n", encoding="utf-8")
        (self.cwd / ".env").write_text("NAME=value\n", encoding="utf-8")
        self.git("add", ".")
        payload, _ = analyze_repo(self.cwd, working_tree=True, include_paths=True)
        self.assertEqual(payload["secret_alert_counts"], {"github-token": 1, "sensitive-file": 1})
        self.assertEqual({len(item) for item in payload["secret_alerts"]}, {3})

        # git commit takes the staged version, whatever the file on disk holds by then.
        mod.write_text("x = 1\ny = 2\n", encoding="utf-8")
        (self.cwd / ".env").unlink()
        payload, code = analyze_repo(self.cwd, working_tree=True, include_paths=True)
        self.assertEqual((code, payload["status"]), (1, "BLOCKED"))
        self.assertEqual(payload["secret_alerts"], [
            {"rule": "sensitive-file", "file": ".env", "line": 0, "version": "staged"},
            {"rule": "github-token", "file": "src/alpha/mod.py", "line": 2, "version": "staged"},
        ])
        detail = {item["name"]: item["detail"] for item in payload["checks"]}["secret-hygiene"]
        self.assertEqual(detail, "2 potential secret or sensitive-file alert(s), 2 only in the staged or committed version")
        self.assertEqual(payload["paths"], ["src/alpha/mod.py"])

    def test_a_diff_over_the_limit_is_reported_as_incomplete(self) -> None:
        # Only the version on disk is too long. The staged one that is read after it is not.
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 12345\n" * 450_000, encoding="utf-8")
        payload, _ = analyze_repo(self.cwd, working_tree=True)
        rows = {item["name"]: item for item in payload["checks"]}
        self.assertEqual(rows["diff-integrity"]["status"], "WARN")
        self.assertTrue(payload["raw_truncated"])

    def test_a_key_that_only_a_commit_holds_is_reported_with_both_options(self) -> None:
        key = "ghp" + "_" + "a1B2" * 9
        mod = self.cwd / "src" / "alpha" / "mod.py"
        self.git("checkout", "-qb", "feat-committed")
        mod.write_text(f"K = '{key}'\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("a key")
        for note in ("removed on disk", "removal staged"):
            with self.subTest(note):
                mod.write_text("x = 2\n", encoding="utf-8")
                payload, code = analyze_repo(self.cwd, base_ref="main", working_tree=True, include_paths=True)
                self.assertEqual((code, [item.get("version") for item in payload["secret_alerts"]]), (1, ["committed"]))
            self.git("add", ".")

    def test_a_file_named_like_a_revision_does_not_stop_the_check(self) -> None:
        (self.cwd / "HEAD").write_text("a file\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("a file named HEAD")
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 2\n", encoding="utf-8")
        payload, _ = analyze_repo(self.cwd, working_tree=True, include_paths=True)
        self.assertEqual(payload["paths"], ["src/alpha/mod.py"])

    def test_an_address_that_only_names_a_variable_holds_no_password(self) -> None:
        rule = dict(_CREDENTIAL_RULES)["db-uri-password"]
        for text in (
            "postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}",
            "postgres://app:{{db-password}}@db/app",
            "mongodb+srv://<username>:<password>@cluster0.example.mongodb.net/",
            "postgresql://postgres:[YOUR-PASSWORD]@db.example.com:5432/postgres",
            "postgres://$DB_USER:$DB_PASSWORD2@$DB_HOST/app",
            "postgres://${process.env.DB_USER!}:${process.env.DB_PASSWORD!}@${process.env.DB_HOST!}/app",
            'postgres://app:${process.env["DB_PASSWORD"]}@db/app',
            "mysql://app:${config?.db?.password}@db/app",
            "postgres://app:${env:DB_PASSWORD}@db/app",
            "postgres://app:$env:DB_PASSWORD@db/app",
            "postgres://%DB_USER%:%DB_PASSWORD%@db/app",
            "redis://app:********@cache/0",
            "postgresql://USER:PASSWORD@HOST:PORT/DATABASE",
            "mysql://app:YOUR_PASSWORD@db/app",
            "redis://localhost:" + "6379/0\u3000\u304a\u554f\u3044\u5408\u308f\u305badmin@example.com",
        ):
            with self.subTest(text):
                self.assertIsNone(rule.search(text))
        for password in (
            "hunter2hunter2", "$ecretP4ssw0rd", "abc{def}ghij", "${PW:-hunter22pass}", "<abc>defghi", "********a",
            'Xk9"mP2vL8nQ', "<hunter2hunter2>", "[hunter2hunter2]", "{os.getenv('PW','hunter2hunter2')}",
            "{{pw|default('hunter2hunter2')}}", "mypassword", "PASSWORD2024", "${PW?hunter22pass}", "${env:-hunter22pass}",
            "%3Chunter22%3E", "%Hunter22pass%", "$env:PW!hunter22",
        ):
            with self.subTest(password):
                self.assertIsNotNone(rule.search(f"postgres://app:{password}@db/app"))

    def test_the_password_in_an_address_has_a_limited_length(self) -> None:
        # Without a limit, twice the addresses on one line take four times as long.
        rule = dict(_CREDENTIAL_RULES)["db-uri-password"]
        for length, found in ((7, False), (8, True), (2048, True), (2049, False)):
            with self.subTest(length):
                self.assertEqual(bool(rule.search("postgres://app:" + "a1" * (length // 2) + "b" * (length % 2) + "@db")), found)

    def test_words_and_templates_that_only_look_like_a_secret_are_allowed(self) -> None:
        rules = dict(_CREDENTIAL_RULES)
        # scikit-learn writes the first one into every notebook that shows a model.
        self.assertIsNone(rules["api-key-sk"].search('<label class="sk' + '-toggleable__label-arrow">'))
        self.assertIsNone(rules["pypi-token"].search("name: pypi-publish-with-trusted-publishing"))
        # Words of other languages that end in "sk" after a letter with an accent.
        for text in ("Gda\u0144sk-Wrzeszcz-Grunwaldzka-12", "p\u00e5sk-kampanj-2024-erbjudande"):
            with self.subTest(text):
                self.assertIsNone(rules["api-key-sk"].search(text))
        for key in ("abcdefgH1" * 4, "FbtulAwq_bAKMnPNNRhUlg", "proj-" + "abcd" * 6, "ant-api03-" + "abcd" * 6):
            with self.subTest(key):
                self.assertIsNotNone(rules["api-key-sk"].search("sk" + f"-{key}"))
        for name, secret in (
            (".env.example", False), ("web/.env.local.example", False), (".env.dist", False),
            (".github/workflows/secrets-scan.yml", False), ("config/secrets.yml", True),
            (".env", True), (".env.local", True), (".env.example.local", True), (".env.examples", True),
        ):
            with self.subTest(name):
                self.assertEqual(_is_secret_filename(name), secret)

    def test_no_common_commit_only_warns(self) -> None:
        self.git("checkout", "-q", "--orphan", "alone")
        self.commit("no common history")
        for working_tree in (False, True):
            with self.subTest(working_tree):
                payload, code = analyze_repo(self.cwd, base_ref="main", working_tree=working_tree)
                self.assertEqual((code, payload["shallow_clone"], payload["counts"]["changed_files"]), (0, True, 0))

    def test_a_key_next_to_korean_text_is_found(self) -> None:
        key = "ghp" + "_" + "a1B2" * 9
        rule = dict(_CREDENTIAL_RULES)["github-token"]
        for text in (f"# \ubc30\ud3ec \ud1a0\ud070\uc740 {key}\uc785\ub2c8\ub2e4", f"\ud1a0\ud070{key}", f"\u4ee4\u724c{key}\u3002"):
            with self.subTest(text):
                self.assertTrue(rule.search(text))

    def test_without_a_base_the_result_says_that_it_covers_the_last_commit(self) -> None:
        self.git("checkout", "-qb", "feat-two")
        for n in (2, 3):
            (self.cwd / "tests" / "test_mod.py").write_text(f"assert {n}\n", encoding="utf-8")
            self.git("add", ".")
            self.commit(f"commit {n}")
        for base, status, detail in (
            ("", "WARN", "Only the last commit scanned, no --base given"),
            ("main", "PASS", "Full diff scanned"),
        ):
            with self.subTest(base):
                payload, _ = analyze_repo(self.cwd, base_ref=base)
                row = next(item for item in payload["checks"] if item["name"] == "diff-integrity")
                self.assertEqual((row["status"], row["detail"]), (status, detail))
        for option, error in (("--base", "invalid_base_ref"), ("--max-pr-size", "invalid_max_pr_size")):
            with self.subTest(option):
                proc = subprocess.run(  # as in --base "$BASE" with an empty variable
                    [sys.executable, "-I", "-B", str(SCRIPT), "--repo", str(self.cwd), option, ""],
                    env=self.env, capture_output=True, text=True, timeout=15, check=False,
                )
                self.assertEqual((proc.returncode, json.loads(proc.stdout)), (2, {"error": error}))

    def test_a_quoted_file_name_is_reported_as_it_is(self) -> None:
        # Windows allows no such file, so the commit is made without one.
        def store(data: str, *args: str) -> str:
            proc = subprocess.run(
                ["git", *args], cwd=self.cwd, env=self.env, input=data.encode("utf-8"),
                capture_output=True, check=True, timeout=10,
            )
            return proc.stdout.decode("ascii").strip()

        blob = store('K = "' + "sk" + "-proj-" + ("A" * 24) + '"\n', "hash-object", "-w", "--stdin")
        inner = store(f"100644 blob {blob}\t.env\0" f"100644 blob {blob}\tkey.py\0", "mktree", "-z")
        outer = store(f'040000 tree {inner}\tsay "caf\u00e9"\t1\x1b\0', "mktree", "-z")
        person = ("-c", "user.name=Example", "-c", "user.email=test@example.invalid")
        head = self.git(*person, "commit-tree", outer, "-p", "main", "-m", "quoted names")
        self.git("update-ref", "refs/heads/feat-quotes", head)
        self.git("symbolic-ref", "HEAD", "refs/heads/feat-quotes")

        payload, code = analyze_repo(self.cwd, base_ref="main", include_paths=True)
        self.assertEqual(code, 1)
        self.assertEqual(
            sorted((f["rule"], f["file"]) for f in payload["secret_alerts"]),
            [
                ("api-key-sk", 'say "caf\u00e9"\t1\x1b/key.py'),
                ("sensitive-file", 'say "caf\u00e9"\t1\x1b/.env'),
            ],
        )

    def test_base_and_working_tree_together_cover_commits_and_open_edits(self) -> None:
        synthetic = "sk" + "-proj-" + ("A" * 24)
        self.git("checkout", "-qb", "feat-both")
        (self.cwd / "src" / "alpha" / "mod.py").write_text(f'K = "{synthetic}"\n', encoding="utf-8")
        self.git("add", ".")
        self.commit("a key")
        (self.cwd / "tests" / "test_mod.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
        (self.cwd / "new.txt").write_text("not added\n", encoding="utf-8")

        payload, code = analyze_repo(self.cwd, base_ref="main", working_tree=True, include_paths=True)
        self.assertEqual((code, payload["status"], payload["base_ref"]), (1, "BLOCKED", "main"))
        self.assertEqual(payload["paths"], ["src/alpha/mod.py", "tests/test_mod.py"])
        self.assertEqual(payload["counts"]["untracked_files"], 1)

    def test_the_first_commit_is_compared_with_an_empty_tree(self) -> None:
        synthetic = "sk" + "-proj-" + ("A" * 24)
        (self.cwd / "src" / "alpha" / "mod.py").write_text(f'K = "{synthetic}"\n', encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "user.name=Example", "-c", "user.email=test@example.invalid", "commit", "-q", "--amend", "-m", "one")
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")

        payload, code = analyze_repo(self.cwd)
        self.assertEqual((code, payload["status"]), (1, "BLOCKED"))
        self.assertEqual((payload["counts"]["changed_files"], payload["base_ref"]), (2, "<empty-tree>"))

    def test_a_file_that_is_not_read_is_named_in_the_result(self) -> None:
        self.git("checkout", "-qb", "feat-binary")
        (self.cwd / "setup.ps1").write_text("$t = 1\n", encoding="utf-16")
        self.git("add", ".")
        self.commit("UTF-16 script")
        payload, code = analyze_repo(self.cwd, base_ref="main")
        detail = {item["name"]: item["detail"] for item in payload["checks"]}["diff-integrity"]
        self.assertEqual((code, detail), (0, "Text changes scanned, 1 binary file(s) not read"))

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

    def test_evidence_and_a_file_that_was_never_added(self) -> None:
        self.git("checkout", "-qb", "feat-new-file")
        (self.cwd / "src" / "alpha" / "mod.py").write_text("x = 9\n", encoding="utf-8")
        self.git("add", ".")
        self.commit("ev commit")
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT.with_name("check_run.py")), "--snapshot-only"],
            cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=15, check=True,
        )
        now = json.loads(proc.stdout)
        ev_file = self.cwd.parent / f"ev-new-{os.getpid()}.json"
        self.addCleanup(lambda: ev_file.unlink(missing_ok=True))
        ev_file.write_text(json.dumps({
            "recorded": now, "current": now, "runner": "completed", "exit_code": 0,
            "counts": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "errors": 0},
        }), encoding="utf-8")

        def outcome(working_tree: bool = False) -> tuple[str, str]:
            result, _ = analyze_repo(self.cwd, base_ref="main", working_tree=working_tree, evidence_path=str(ev_file))
            row = result["summary"]["execution_evidence"]
            return row["status"], row["reason"]

        self.assertEqual(outcome(), ("PASS", "observed_pass"))
        self.assertEqual(outcome(working_tree=True), ("PASS", "observed_pass"))
        (self.cwd / "new.txt").write_text("not added\n", encoding="utf-8")
        self.assertEqual(outcome(), ("WARN", "stale"))  # an error with a stack trace before
        self.assertEqual(outcome(working_tree=True), ("WARN", "stale"))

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
