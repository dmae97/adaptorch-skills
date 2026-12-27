"""Run named unittest checks in a trusted Git checkout and classify aggregate evidence."""

from __future__ import annotations

import functools
import gc
import hashlib
import inspect
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from types import CoroutineType, FunctionType, MethodType, TracebackType
from typing import Any, Literal, cast

SCRIPT = Path(__file__).resolve()
USAGE = (
    "python tools/check_run.py [--include-observation] [--timeout 1..600] "
    "module.Class[.test] ... | --snapshot-only"
)
_TIMEOUT_RE = re.compile(r"[0-9]{1,3}")
_OUTCOME_RANK: dict[str, int] = {
    "pass": 1,
    "skip": 2,
    "fail": 3,
    "unexpected_success": 4,
    "error": 5,
}
_warnings = cast(Any, warnings)  # for the private names that Result needs
_ErrInfo = (
    tuple[type[BaseException], BaseException, TracebackType]
    | tuple[None, None, None]
)
_OptErrInfo = _ErrInfo | None


class Blocked(Exception):
    """A fixed reason code, never a project path or a raw exception."""


def git(cwd: Path | None, *args: str) -> bytes:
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


def _check_no_symlink_parents(root: Path, rel_path: Path) -> None:
    current = root
    for part in rel_path.parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return
        except NotADirectoryError:
            raise Blocked("unsupported_file") from None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise Blocked("unsupported_file")


def snapshot() -> dict[str, str]:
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
    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for entry in index.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        tag, mode, _, stage = meta.split()
        if stage != b"0":
            raise Blocked("conflict")
        if tag != b"H" or mode not in (b"100644", b"100755"):
            raise Blocked("unsupported_index")
        rel_path = Path(os.fsdecode(name))
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise Blocked("unsupported_file")
        _check_no_symlink_parents(root, rel_path)
        path = root / rel_path
        try:
            info = path.lstat()
        except FileNotFoundError:
            digest.update(b"missing\0")
            continue
        except NotADirectoryError:
            raise Blocked("unsupported_file") from None
        if not stat.S_ISREG(info.st_mode) or not path.resolve().is_relative_to(root):
            raise Blocked("unsupported_file")
        content = hashlib.sha256()
        try:
            fd = os.open(path, open_flags)
        except OSError:
            raise Blocked("unsupported_file") from None
        try:
            fd_info = os.fstat(fd)
            if not stat.S_ISREG(fd_info.st_mode):
                raise Blocked("unsupported_file")
            handle = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            while chunk := handle.read(131072):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Blocked("snapshot_limit")
                content.update(chunk)
        digest.update(
            b"file\0" + (fd_info.st_mode & 0xFFFFFFFF).to_bytes(4, "big") + content.digest()
        )
    return {"revision": revision, "diff_sha256": digest.hexdigest()}


def _iter_cases(suite: unittest.TestSuite) -> list[unittest.TestCase]:
    cases: list[unittest.TestCase] = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            cases.extend(_iter_cases(item))
        else:
            cases.append(item)
    return cases


def _unstarted(value: object) -> bool:
    """Tell whether this is a coroutine or generator whose body has not run."""
    if inspect.iscoroutine(value):
        return inspect.getcoroutinestate(value) == inspect.CORO_CREATED
    if inspect.isgenerator(value):
        return inspect.getgeneratorstate(value) == inspect.GEN_CREATED
    return inspect.isasyncgen(value)


def _from_mock(coroutine: CoroutineType[Any, Any, Any]) -> bool:
    """A call of an AsyncMock, or of an async function that autospec replaces, has no body to miss."""
    if coroutine.__qualname__ == "AsyncMockMixin._execute_mock_call":
        return True
    frame = coroutine.cr_frame
    return frame is not None and "_checksig_" in frame.f_globals  # autospec since Python 3.13


class Result(unittest.TestResult):
    """Track one highest-severity outcome per leaf test case plus fixture events."""

    def __init__(self) -> None:
        super().__init__()
        self.outcomes: dict[int, str] = {}
        self.fixture_errors = 0
        self.fixture_skips = 0
        self.running: unittest.TestCase | None = None
        self.early: list[str] = []
        self.own_method: object = None
        self.returned: object = None
        self.awaited = True
        self.warn_never_awaited = _warnings._warn_unawaited_coroutine
        self.show_warning = _warnings._showwarnmsg_impl
        self.show_exception = threading.excepthook

    def watch(self) -> None:
        """Hook into two things that unittest does not count."""
        # Python calls this function for each coroutine that it frees before anything awaited it. It is private.
        # A filter for the warning would be public, but projects and libraries read and change warnings.filters.
        _warnings._warn_unawaited_coroutine = self.never_awaited
        threading.excepthook = self.thread_ended

    def startTest(self, test: unittest.TestCase) -> None:
        """Watch the test method. unittest drops what it returns, so a body behind a coroutine or generator may never run."""
        name = getattr(test, "_testMethodName", "")
        method: Any = getattr(test, name, None)
        self.running = test
        self.own_method = vars(test).get(name)
        self.awaited = True
        if callable(method) and not inspect.iscoroutinefunction(method):

            @functools.wraps(method)
            def call(*args: Any, **kwargs: Any) -> Any:
                self._unwatch(test)
                self.returned = method(*args, **kwargs)
                return self.returned

            vars(test)[name] = call
        # Any other object that looks like a coroutine function stays in place. It may run the coroutine itself.
        elif type(method) in (FunctionType, MethodType):
            self.awaited = False

            @functools.wraps(method)
            async def call_async(*args: Any, **kwargs: Any) -> Any:
                self.awaited = True
                self._unwatch(test)
                self.returned = await method(*args, **kwargs)
                return self.returned

            vars(test)[name] = call_async
        super().startTest(test)
        for outcome in self.early:
            self._record(test, outcome)
        self.early.clear()

    def _unwatch(self, test: unittest.TestCase) -> None:
        """Put the test's own method back. Its body can look at it, as flushWarnings([self.test_x]) of Twisted does."""
        name = getattr(test, "_testMethodName", "")
        vars(test).pop(name, None)
        if self.own_method is not None:
            vars(test)[name] = self.own_method

    def stopTest(self, test: unittest.TestCase) -> None:
        self._unwatch(test)
        self.returned = None
        super().stopTest(test)

    def never_awaited(self, coroutine: CoroutineType[Any, Any, Any]) -> None:
        """unittest does not see a coroutine that nothing awaits. Python only prints a warning."""
        # A test that records warnings, as assertWarns() does, expects this one. A mock of asyncio.run keeps its
        # coroutine until some later garbage collection, which marks it first. That says nothing about a test.
        recorded = _warnings._showwarnmsg_impl is not self.show_warning
        if not (recorded or gc.is_finalized(coroutine) or _from_mock(coroutine)):
            self._event("skip")
        self.warn_never_awaited(coroutine)

    def thread_ended(self, args: threading.ExceptHookArgs) -> None:
        """unittest does not see an exception that ends another thread."""
        if args.exc_type is not SystemExit:
            expected = AssertionError if self.running is None else self.running.failureException
            self._event("fail" if issubclass(args.exc_type, expected) else "error")
        self.show_exception(args)

    def _event(self, outcome: str) -> None:
        """Count it for the test that runs or ran last. Before the first test, keep it for that one."""
        if self.running is None:
            self.early.append(outcome)
        else:
            self._record(self.running, outcome)

    def _record(self, test: unittest.TestCase, outcome: str) -> None:
        key = id(test)
        current = self.outcomes.get(key)
        if current is None or _OUTCOME_RANK[outcome] > _OUTCOME_RANK[current]:
            self.outcomes[key] = outcome

    def addSuccess(self, test: unittest.TestCase) -> None:
        # A coroutine that the test keeps gives no warning. Not isinstance(): that can run code of a lazy object.
        # list() first: a thread of the test can still add attributes.
        kept = [value for value in list(vars(test).values()) if type(value) is CoroutineType]
        forgotten = any(_unstarted(value) and not _from_mock(value) for value in kept)
        ran = self.awaited and not forgotten and not _unstarted(self.returned)
        self._record(test, "pass" if ran else "skip")
        super().addSuccess(test)

    def addFailure(self, test: unittest.TestCase, err: _ErrInfo) -> None:
        self._record(test, "fail")
        super().addFailure(test, err)

    def addError(self, test: unittest.TestCase, err: _ErrInfo) -> None:
        if isinstance(cast(object, test), unittest.TestCase):
            self._record(test, "error")
        else:
            self.fixture_errors += 1
        super().addError(test, err)

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        if isinstance(cast(object, test), unittest.TestCase):
            # A skip inside subTest arrives with the subtest. It counts for the test around it.
            owner = getattr(test, "test_case", None)
            self._record(owner if isinstance(owner, unittest.TestCase) else test, "skip")
        else:
            self.fixture_skips += 1
        super().addSkip(test, reason)

    def addExpectedFailure(self, test: unittest.TestCase, err: _ErrInfo) -> None:
        self._record(test, "skip")
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        self._record(test, "unexpected_success")
        super().addUnexpectedSuccess(test)

    def addSubTest(
        self,
        test: unittest.TestCase,
        subtest: unittest.TestCase,
        err: _OptErrInfo,
    ) -> None:
        if err is not None:
            exc_type = err[0]
            if exc_type is not None and issubclass(exc_type, unittest.SkipTest):
                self._record(test, "skip")
            elif exc_type is not None and issubclass(exc_type, test.failureException):
                self._record(test, "fail")
            else:
                self._record(test, "error")
        super().addSubTest(test, subtest, err)


def worker(path: Path, selectors: list[str]) -> int:
    sys.path.insert(0, os.getcwd())
    suites = [unittest.TestLoader().loadTestsFromName(name) for name in selectors]
    sizes = [suite.countTestCases() for suite in suites]
    if any(sizes) and not all(sizes):
        return 2  # An empty selector must not disappear behind a passing one.
    cases = [case for suite in suites for case in _iter_cases(suite)]
    if len({case.id() for case in cases}) != len(cases):
        return 2  # Overlapping selectors must not inflate test counts.
    expected_total = sum(sizes)
    result = Result()
    result.watch()
    unittest.TestSuite(suites).run(result)
    if result.unexpectedSuccesses or "unexpected_success" in result.outcomes.values():
        return 2

    passed = sum(1 for value in result.outcomes.values() if value == "pass")
    failed = sum(1 for value in result.outcomes.values() if value == "fail")
    errors = sum(1 for value in result.outcomes.values() if value == "error")
    skipped = sum(1 for value in result.outcomes.values() if value == "skip")

    if result.fixture_errors > 0:
        unaccounted = max(0, expected_total - len(result.outcomes))
        if unaccounted > 0:
            errors += unaccounted
            total = expected_total
        else:
            errors += result.fixture_errors
            total = passed + failed + skipped + errors
    elif result.fixture_skips > 0 and len(result.outcomes) < expected_total:
        skipped += expected_total - len(result.outcomes)
        total = expected_total
    else:
        if len(result.outcomes) != expected_total or result.testsRun != expected_total:
            return 2
        total = expected_total

    counts = {
        "total": total,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
    }
    if total != passed + failed + skipped + errors:
        return 2
    with path.open("x", encoding="utf-8") as out:
        json.dump(counts, out)
    return 0 if failed == 0 and errors == 0 else 1


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def observe(
    selectors: list[str],
    timeout: int,
) -> tuple[Literal["completed", "timeout", "unavailable", "error"], int | None, dict[str, int] | None]:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp).resolve() / "counts.json"
        try:
            bootstrap = (
                "import runpy,sys,pathlib; "
                "worker = runpy.run_path(sys.argv[1])['worker']; "
                "sys.exit(worker(pathlib.Path(sys.argv[2]),sys.argv[3:]))"
            )
            proc = subprocess.Popen(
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
                start_new_session=(os.name != "nt"),
            )
            try:
                returncode = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_process_group(proc)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                return "timeout", None, None
        except OSError:
            return "unavailable", None, None
        if (
            returncode not in (0, 1)
            or not report.is_file()
            or report.stat().st_size > 1024
        ):
            return "error", None, None
        loaded: Any = json.loads(report.read_bytes())
        if not isinstance(loaded, dict):
            return "error", None, None
        return "completed", returncode, loaded


def abort(verdict: str, reason: str) -> int:
    print(
        json.dumps(
            {
                "verdict": verdict,
                "reason": reason,
                "scope": None,
                "counts": None,
                "missing_count": None,
            },
            sort_keys=True,
        )
    )
    return 2


def parse_args(args: list[str]) -> tuple[bool, bool, int, list[str]] | str:
    """Parse CLI flags in any order before selectors; return an error reason on invalid usage."""
    include = False
    snapshot_only = False
    timeout_seen = False
    timeout = 60
    selectors: list[str] = []
    idx = 0
    end_of_flags = False

    while idx < len(args):
        token = args[idx]
        if not end_of_flags and token == "--":
            end_of_flags = True
            idx += 1
            continue
        if not end_of_flags and token.startswith("-"):
            if token == "--include-observation":
                if include:
                    return "usage"
                include = True
                idx += 1
                continue
            if token == "--snapshot-only":
                if snapshot_only:
                    return "usage"
                snapshot_only = True
                idx += 1
                continue
            if token == "--timeout":
                if timeout_seen or idx + 1 >= len(args):
                    return "usage"
                raw_timeout = args[idx + 1]
                if not _TIMEOUT_RE.fullmatch(raw_timeout):
                    return "usage"
                timeout = int(raw_timeout)
                timeout_seen = True
                idx += 2
                continue
            if token.startswith("--timeout="):
                if timeout_seen:
                    return "usage"
                raw_timeout = token.split("=", 1)[1]
                if not _TIMEOUT_RE.fullmatch(raw_timeout):
                    return "usage"
                timeout = int(raw_timeout)
                timeout_seen = True
                idx += 1
                continue
            return "usage"
        end_of_flags = True
        selectors.append(token)
        idx += 1

    if snapshot_only:
        if include or timeout_seen or selectors:
            return "usage"
        return False, True, timeout, []

    if (
        not 1 <= timeout <= 600
        or not 1 <= len(selectors) <= 64
        or any(
            len(name) > 256 or not all(part.isidentifier() for part in name.split("."))
            for name in selectors
        )
    ):
        return "usage"
    if len(set(selectors)) != len(selectors):
        return "duplicate_selector"
    return include, False, timeout, selectors


def main(args: list[str]) -> int:
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    parsed = parse_args(args)
    if isinstance(parsed, str):
        return abort("invalid", parsed)
    include, snapshot_only, timeout, selectors = parsed
    try:
        if snapshot_only:
            print(json.dumps(snapshot(), sort_keys=True))
            return 0
        before = snapshot()
        runner, code, counts = observe(selectors, timeout)
        data: dict[str, Any] = {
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
        result: dict[str, Any] = json.loads(verdict.stdout)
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
