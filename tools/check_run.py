"""Run named unittest checks in a trusted Git checkout and classify aggregate evidence."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve()
USAGE = "python tools/check_run.py [--include-observation] [--timeout 1..600] module.Class[.test] ..."


class Blocked(Exception):
    """A fixed reason code, never a project path or a raw exception."""


def git(cwd, *args):
    return subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.untrackedCache=false",
            *args,
        ],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=True,
    ).stdout


def snapshot():
    # Hash actual tracked bytes as well as the index. No Git diff driver, textconv
    # or clean filter is needed. Staging the same worktree contents changes the ID.
    root = Path(os.fsdecode(git(None, "rev-parse", "--show-toplevel").rstrip(b"\r\n")))
    root = root.resolve()
    revision = git(root, "rev-parse", "--verify", "HEAD").strip().decode("ascii")
    if git(root, "ls-files", "--others", "--exclude-standard", "-z"):
        raise Blocked("untracked")
    index = git(root, "ls-files", "-v", "--stage", "-z")
    digest = hashlib.sha256(index)
    remaining = 512 * 1024 * 1024
    for entry in index.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        tag, mode, _, stage = meta.split()
        if stage != b"0":
            raise Blocked("conflict")
        if tag != b"H" or mode not in (b"100644", b"100755"):
            raise Blocked("unsupported_index")
        path = root / os.fsdecode(name)
        try:
            info = path.lstat()
        except FileNotFoundError:
            digest.update(b"missing\0")
            continue
        if not stat.S_ISREG(info.st_mode) or not path.resolve().is_relative_to(root):
            raise Blocked("unsupported_file")
        content = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(131072):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Blocked("snapshot_limit")
                content.update(chunk)
        digest.update(b"file\0" + info.st_mode.to_bytes(4, "big") + content.digest())
    return {"revision": revision, "diff_sha256": digest.hexdigest()}


class Result(unittest.TestResult):
    passed = 0

    def addSuccess(self, test):
        self.passed += 1
        super().addSuccess(test)


def worker(path, selectors):
    sys.path.insert(0, os.getcwd())
    suites = [unittest.TestLoader().loadTestsFromName(name) for name in selectors]
    sizes = [suite.countTestCases() for suite in suites]
    if any(sizes) and not all(sizes):
        return 2  # An empty selector must not disappear behind a passing one.
    result = Result()
    unittest.TestSuite(suites).run(result)
    counts = {
        "total": result.testsRun,
        "passed": result.passed,
        "failed": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped) + len(result.expectedFailures),
    }
    # Class setup errors and multiple failed subtests can report events rather
    # than cases. Never manufacture a pass count by subtracting those events.
    events = result.passed + counts["failed"] + counts["errors"] + counts["skipped"]
    if (
        result.unexpectedSuccesses
        or result.testsRun != sum(sizes)
        or events != result.testsRun
    ):
        return 2
    with path.open("x", encoding="utf-8") as out:
        json.dump(counts, out)
    return 0 if result.wasSuccessful() else 1


def observe(selectors, timeout):
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp).resolve() / "counts.json"
        try:
            bootstrap = (
                "import runpy,sys,pathlib; "
                "worker = runpy.run_path(sys.argv[1])['worker']; "
                "sys.exit(worker(pathlib.Path(sys.argv[2]),sys.argv[3:]))"
            )
            run = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    bootstrap,
                    str(SCRIPT),
                    str(report),
                    *selectors,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return "timeout", None, None
        except OSError:
            return "unavailable", None, None
        if (
            run.returncode not in (0, 1)
            or not report.is_file()
            or report.stat().st_size > 1024
        ):
            return "error", None, None
        return "completed", run.returncode, json.loads(report.read_bytes())


def abort(verdict, reason):
    print(
        json.dumps(
            {
                "verdict": verdict,
                "reason": reason,
                "scope": None,
                "counts": None,
                "missing_count": None,
            }
        )
    )
    return 2


def main(args):
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    include = args[:1] == ["--include-observation"]
    if include:
        args = args[1:]
    timeout = 60
    if args[:1] == ["--timeout"]:
        if len(args) < 2 or not re.fullmatch(r"[0-9]{1,3}", args[1]):
            return abort("invalid", "usage")
        timeout, args = int(args[1]), args[2:]
    if (
        not 1 <= timeout <= 600
        or not 1 <= len(args) <= 64
        or any(
            len(name) > 256 or not all(part.isidentifier() for part in name.split("."))
            for name in args
        )
    ):
        return abort("invalid", "usage")
    try:
        before = snapshot()
        runner, code, counts = observe(args, timeout)
        data = {
            "recorded": before,
            "current": snapshot(),
            "runner": runner,
            "exit_code": code,
            "counts": counts,
        }
        verdict = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(SCRIPT.with_name("evidence.py")),
                "--input",
                "-",
            ],
            input=json.dumps(data).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        if verdict.returncode not in (0, 1, 2) or not verdict.stdout:
            return abort("environment_error", "evaluator")
        result = json.loads(verdict.stdout)
        if include and result["verdict"] != "invalid":
            result["observation"] = data
        print(json.dumps(result, sort_keys=True))
        return verdict.returncode
    except Blocked as exc:
        return abort("inconclusive", str(exc))
    except (OSError, ValueError, subprocess.SubprocessError):
        return abort("environment_error", "observation_unavailable")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
