"""The script that ships inside adaptorch-verify, run as an agent would run it."""

from __future__ import annotations

import html
import json
import os
import py_compile
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / "skills" / "adaptorch-verify" / "scripts" / "test_gate.py"

# A test runner without packages. It writes JUnit XML and exits 1 when an assertion fails.
RUNNER = """import importlib.util, pathlib, sys
sys.path.insert(0, str(pathlib.Path.cwd()))
cases = []
for path in sorted(pathlib.Path("tests").glob("test_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in [n for n in vars(module) if n.startswith("test_")]:
        if name in getattr(module, "SKIP", ()):
            cases.append((name, "<skipped/>"))
            continue
        try:
            getattr(module, name)()
            cases.append((name, ""))
        except AssertionError:
            cases.append((name, "<failure/>"))
pathlib.Path("report.xml").write_text("<testsuite>" + "".join(
    f"<testcase classname='t' name='{n}'>{b}</testcase>" for n, b in cases) + "</testsuite>")
sys.exit(any(b == "<failure/>" for _, b in cases))
"""
RATE = "def rate(weight):\n    return 500 + weight\n"
FIXED = "def rate(weight):\n    return 500\n"
TESTS = "from rate import rate\n\n\ndef test_flat():\n    assert rate(3) == 500\n\n\ndef test_zero():\n    assert rate(0) == 500\n"


class BundledGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._temp.cleanup)
        self.repo = Path(self._temp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.write({"rate.py": RATE, "tests/test_rate.py": TESTS, "run_tests.py": RUNNER, ".gitignore": "report.xml\n__pycache__/\n"})
        self.commit()

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            check=True, capture_output=True,
        )

    def write(self, files: dict[str, str]) -> None:
        for name, body in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def gate(self, *options: str, stdin: str = "", command: tuple[str, ...] = ("run_tests.py",)) -> tuple[int, dict, str]:
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(GATE), "--report", "report.xml", *options, "--", sys.executable, *command],
            # An agent can end in any folder. A hook finds its project by CLAUDE_PROJECT_DIR.
            cwd=self.repo.parent if "--hook" in options else self.repo,
            input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
            env={**os.environ, "PYTHONUTF8": "1", "CLAUDE_PROJECT_DIR": str(self.repo)},
        )
        return done.returncode, json.loads(done.stdout or "{}"), done.stderr

    def test_a_fix_passes_with_its_counts(self) -> None:
        self.write({"rate.py": FIXED})
        code, result, text = self.gate()
        self.assertEqual((code, result["verdict"], result["executed"], result["skipped"]), (0, "PASS", 2, 0), text)
        self.assertFalse(result["is_correctness_proof"])

    def test_a_failed_command_is_a_fail(self) -> None:
        code, result, _ = self.gate()
        self.assertEqual((code, result["verdict"], result["exit_code"], result["failed"]), (1, "FAIL", 1, ["t::test_flat"]))

    def test_an_exit_code_1_behind_passing_tests_is_a_fail(self) -> None:
        # The recipe before 1.3.0 recorded the exit code of the next command and called this a pass.
        self.write({"rate.py": FIXED, "late.py": "import runpy, sys\ntry:\n    runpy.run_path('run_tests.py')\nexcept SystemExit:\n    pass\nsys.exit(1)\n"})
        code, result, _ = self.gate(command=("late.py",))
        self.assertEqual((code, result["verdict"], result["reasons"]), (1, "FAIL", ["COMMAND_FAILED"]))

    def test_a_skipped_failing_test_is_named(self) -> None:
        self.write({"tests/test_rate.py": TESTS + "\n\nSKIP = ('test_flat',)\n"})
        code, result, _ = self.gate()
        self.assertEqual((code, result["verdict"], result["no_longer_run"]), (2, "HOLD", ["t::test_flat"]))

    def test_a_rewritten_expectation_is_named_after_a_commit(self) -> None:
        self.git("branch", "before")
        self.write({"tests/test_rate.py": TESTS.replace("rate(3) == 500", "rate(3) == 503")})
        self.commit()
        code, result, _ = self.gate("--base", "before")
        self.assertEqual((code, result["verdict"], result["rewritten"]), (2, "REVIEW", ["t::test_flat"]))
        shown = {"test": "t::test_flat", "count": 1, "what": "rewritten", "file": "tests/test_rate.py", "line": 5, "also_edited": []}
        self.assertEqual(result["edits"], [{**shown, "diff": ["- assert rate(3) == 500", "+ assert rate(3) == 503"]}])

    def test_a_new_test_counts_when_it_fails_without_the_change(self) -> None:
        more = "from rate import rate\n\n\ndef test_heavy():\n    assert rate(9) == 500\n\n\ndef test_always():\n    assert rate(0) == 500\n"
        self.write({"rate.py": FIXED, "tests/test_more.py": more})
        _, result, text = self.gate()
        self.assertEqual((result["verdict"], result["new_or_edited_count"], result["fail_without_change"]), ("PASS", 2, ["t::test_heavy"]), text)
        self.assertIsNone(self.gate("--no-proof")[1]["fail_without_change"])

    def test_files_that_change_during_the_run_are_held(self) -> None:
        self.write({"touch.py": "import runpy\nopen('new.txt', 'w').write('x')\nrunpy.run_path('run_tests.py')\n"})
        self.write({"edit.py": "import runpy\nopen('rate.py', 'a').write('# x')\nrunpy.run_path('run_tests.py')\n"})
        self.commit()
        self.write({"rate.py": FIXED})
        self.assertEqual(self.gate(command=("touch.py",))[1]["reasons"], [])  # a file that the run leaves behind
        code, result, _ = self.gate(command=("edit.py",))
        self.assertEqual((code, result["verdict"], result["reasons"]), (2, "HOLD", ["CHANGED_WHILE_RUNNING"]))

    def test_the_installed_skill_does_not_pass_for_a_test_of_the_project(self) -> None:
        self.git("rm", "-q", "tests/test_rate.py")
        script = GATE.read_text(encoding="utf-8")
        self.write({f"{folder}/adaptorch-verify/scripts/test_gate.py": script for folder in (".agents/skills", ".claude/skills", "skills")})
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(GATE)], cwd=self.repo, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
        )
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("no test command was found", done.stderr)

    def test_a_compiled_new_test_does_not_run_in_place_of_the_old_one(self) -> None:
        case = "import unittest\n\nfrom rate import rate\n\n\nclass Rate(unittest.TestCase):\n    def test_flat(self):\n        self.assertEqual(rate(3), 500)\n"
        self.write({".gitignore": "report.xml\n", "test_rate_unit.py": case})
        self.commit()
        self.write({"test_rate_unit.py": case.replace("500", "503")})
        # Python takes a compiled file for current when size and second fit. This kind it never checks.
        py_compile.compile(str(self.repo / "test_rate_unit.py"), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(GATE), "--", sys.executable, "-m", "unittest"],
            cwd=self.repo, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
        )
        self.assertEqual(json.loads(done.stdout or "{}").get("rewritten"), ["test_rate_unit.Rate::test_flat"], done.stdout + done.stderr)

    def test_the_hook_reminds_once_and_ignores_a_clean_tree(self) -> None:
        self.assertEqual(self.gate("--hook", stdin="{}")[0], 0)
        self.write({"tests/test_rate.py": TESTS + "\n\nSKIP = ('test_flat',)\n"})
        code, output, text = self.gate("--hook", stdin='{"stop_hook_active": false}')
        self.assertEqual((code, output), (2, {}))  # stdout belongs to Claude Code
        self.assertIn("t::test_flat was skipped", text)
        self.assertEqual(self.gate("--hook", stdin='{"stop_hook_active": true}')[0], 0)

    def test_the_picture_in_the_readme_shows_what_the_demo_prints(self) -> None:
        done = subprocess.run([sys.executable, "-I", "-B", str(GATE), "--demo"], capture_output=True, text=True, encoding="utf-8", timeout=120, check=True)
        picture = html.unescape(re.sub(r"<[^>]+>", " ", (GATE.parents[3] / "docs" / "test-gate.svg").read_text(encoding="utf-8")))
        words = " ".join(picture.split())
        for line in done.stdout.split("REVIEW", 1)[1].split("\n\n")[:2]:
            self.assertIn(" ".join(line.split()), words)

    def test_a_gate_that_cannot_start_gives_no_verdict(self) -> None:
        code, result, text = self.gate("--base", "no-such-branch")
        self.assertEqual((code, result), (3, {}))
        self.assertIn("test gate:", text)
        # A hook that cannot check does not let the turn end as if it had.
        self.assertEqual(self.gate("--hook", "--base", "no-such-branch", stdin="{}")[0], 2)


if __name__ == "__main__":
    unittest.main()
