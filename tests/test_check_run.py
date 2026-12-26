"""End-to-end tests use a temporary repository, never the caller's Git index."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "tools" / "check_run.py"
PROJECT = """import asyncio, functools, gc, sys, threading, time, unittest, os, warnings
from pathlib import Path
from unittest import mock

def passes_on(function):
    @functools.wraps(function)
    def call(*args):
        return function(*args)
    return call

def awaits(function):
    @functools.wraps(function)
    def call(*args):
        return asyncio.run(function(*args))
    return call

class Calls:
    # Looks like the function that it calls, as the objects of the wrapt package do.
    __class__ = property(lambda self: type(self.__wrapped__))
    def __init__(self, function):
        self.__wrapped__ = function
    def __getattr__(self, name):
        return getattr(self.__wrapped__, name)
    def __get__(self, owner, kind=None):
        return self if owner is None else type(self)(self.__wrapped__.__get__(owner, kind))
    def __call__(self, *args):
        return self.__wrapped__(*args)

class Awaits(Calls):
    def __call__(self, *args):
        return asyncio.run(self.__wrapped__(*args))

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

class NeverRuns(unittest.TestCase):
    async def test_coroutine(self):
        self.fail("private_marker")

    def test_generator(self):
        yield self.fail("private_marker")

    async def test_async_generator(self):
        yield self.fail("private_marker")

    @passes_on
    async def test_coroutine_behind_a_decorator(self):
        self.fail("private_marker")

    @mock.patch("os.getcwd")
    def test_generator_behind_a_decorator(self, _):
        yield self.fail("private_marker")

class NeverRunsInOwnRun(unittest.TestCase):
    def run(self, result=None):
        return super().run(result)

    async def test_coroutine(self):
        self.fail("private_marker")

class NeverRunsWithLoop(unittest.IsolatedAsyncioTestCase):
    def test_generator(self):
        yield self.fail("private_marker")

    async def test_async_generator(self):
        yield self.fail("private_marker")

class Runs(unittest.IsolatedAsyncioTestCase):
    async def test_good(self):
        self.assertEqual(1, 1)

    async def test_bad(self):
        self.fail("private_marker")

    @passes_on
    async def test_bad_behind_a_decorator(self):
        self.fail("private_marker")

class Awaited(unittest.TestCase):
    @awaits
    async def test_good(self):
        self.assertEqual(1, 1)

    @awaits
    async def test_bad(self):
        self.fail("private_marker")

class AwaitedByAnObject(unittest.TestCase):
    @Awaits
    async def test_good(self):
        self.assertEqual(1, 1)

    @Awaits
    async def test_bad(self):
        self.fail("private_marker")

class CalledByAnObject(unittest.IsolatedAsyncioTestCase):
    @Calls
    async def test_good(self):
        self.assertEqual(1, 1)

    @Calls
    async def test_bad(self):
        self.fail("private_marker")

class NeverRunsBehindAnObject(unittest.TestCase):
    @Calls
    async def test_coroutine(self):
        self.fail("private_marker")

    @Calls
    def test_generator(self):
        yield self.fail("private_marker")

class Bound(unittest.IsolatedAsyncioTestCase):
    async def check(self, number):
        self.assertEqual(number, 1, "private_marker")

    test_good = functools.partialmethod(check, 1)
    test_bad = functools.partialmethod(check, 2)

class TakesNoNewTests(unittest.IsolatedAsyncioTestCase):
    def __setattr__(self, name, value):
        if name.startswith("test"):
            raise AttributeError("private_marker")
        super().__setattr__(name, value)

    def test_good(self):
        self.assertEqual(1, 1)

    async def test_bad(self):
        self.fail("private_marker")

class SetsItsOwnMethod(unittest.TestCase):
    def run(self, result=None):
        name, method = self._testMethodName, getattr(self, self._testMethodName)
        setattr(self, name, lambda: method())
        super().run(result)
        delattr(self, name)

    def test_good(self):
        self.assertEqual(1, 1)

    def test_bad(self):
        self.fail("private_marker")

class LooksAtItself(unittest.TestCase):
    # flushWarnings([self.test_good]) of Twisted reads the code of the test.
    def test_good(self):
        self.assertEqual(self.test_good.__code__.co_name, "test_good")

    def test_bad(self):
        self.assertEqual(self.test_bad.__code__.co_name, "private_marker")

class LooksAtItselfInALoop(unittest.IsolatedAsyncioTestCase):
    async def test_good(self):
        self.assertEqual(self.test_good.__code__.co_name, "test_good")

    async def test_bad(self):
        self.assertEqual(self.test_bad.__code__.co_name, "private_marker")

class WarnsWithoutText(unittest.TestCase):
    # unittest in Python 3.14.6 does this itself when a test in IsolatedAsyncioTestCase returns a value.
    def test_good(self):
        warnings.warn(("private_marker",), DeprecationWarning)

    def test_bad(self):
        warnings.warn(("private_marker",), DeprecationWarning)
        self.fail("private_marker")

class NeverRunsWithoutAWarning(unittest.TestCase):
    kept = []

    async def body(self):
        self.fail("private_marker")

    def setUp(self):
        warnings.simplefilter("ignore")

    async def test_coroutine(self):
        self.fail("private_marker")

    def test_returned(self):
        self.kept.append(self.body())
        return self.kept[-1]

class NeverRunsWhileWarningsAreRecorded(unittest.TestCase):
    def setUp(self):
        recorder = warnings.catch_warnings(record=True)
        recorder.__enter__()
        self.addCleanup(recorder.__exit__)

    async def test_coroutine(self):
        self.fail("private_marker")

class NeverRunsWithoutAWarningInALoop(unittest.IsolatedAsyncioTestCase):
    kept = []

    async def body(self):
        self.fail("private_marker")

    async def test_returned(self):
        warnings.simplefilter("ignore")
        self.kept.append(self.body())
        return self.kept[-1]

    def steps(self):
        yield
        self.fail("private_marker")

    async def test_returned_generator(self):
        return self.steps()

class PartNeverRuns(unittest.IsolatedAsyncioTestCase):
    async def check(self):
        self.fail("private_marker")

    async def test_forgotten_await(self):
        self.check()

    def test_forgotten_run(self):
        self.check()

    def test_forgotten_and_ignored(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.check()

    def test_forgotten_and_strict(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.check()

    def test_forgotten_while_another_thread_collects(self):
        thread = threading.Thread(target=CollectsSlowly.collect)
        thread.start()
        CollectsSlowly.started.wait(5)
        self.check()
        CollectsSlowly.finish.set()
        thread.join()

class CollectsSlowly:
    started, finish = threading.Event(), threading.Event()

    @classmethod
    def collect(cls):
        garbage = cls()
        garbage.myself = garbage
        del garbage
        gc.collect()

    def __del__(self):
        self.started.set()
        self.finish.wait(5)

class PartNeverRunsTwice(unittest.TestCase):
    async def check(self):
        self.fail("private_marker")

    def forget(self):
        self.check()

    def test_a(self):
        self.forget()

    def test_b(self):
        self.forget()

class PartKept(unittest.IsolatedAsyncioTestCase):
    # Python gives no warning while the test still holds the coroutine.
    async def check(self):
        self.fail("private_marker")

    async def asyncSetUp(self):
        self.order = self.check() if self._testMethodName == "test_from_setup" else None

    async def test_from_setup(self):
        self.assertIsNotNone(self.order)

    async def test_on_self(self):
        self.ok = self.check()
        self.assertTrue(self.ok)

class PatchedRun(unittest.TestCase):
    async def main(self):
        self.fail("private_marker")

    def test_kept(self):
        with mock.patch("asyncio.run") as run:
            asyncio.run(self.main())
        run.assert_called_once()

    def test_dropped(self):
        with mock.patch("asyncio.run", lambda coroutine: None):
            asyncio.run(self.main())

    def test_closed(self):
        with mock.patch("asyncio.run", lambda coroutine: coroutine.close()):
            asyncio.run(self.main())

class CollectsGarbage(unittest.TestCase):
    def test_a(self):
        gc.collect()

class ThreadInSetUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        thread = threading.Thread(target=cls().assertEqual, args=(1, 2))
        thread.start()
        thread.join()

    def test_a(self):
        self.assertEqual(1, 1)

    def test_b(self):
        self.assertEqual(1, 1)

class CoroutineInSetUp(unittest.TestCase):
    @classmethod
    async def setUpClass(cls):
        raise AssertionError("private_marker")

    def test_a(self):
        self.assertEqual(1, 1)

class Lazy:
    # Reading the class of a lazy object can run code, as in Django.
    @property
    def __class__(self):
        raise ValueError("private_marker")

class NothingMissed(unittest.IsolatedAsyncioTestCase):
    async def send(self):
        self.fail("private_marker")

    async def test_mock(self):
        mock.AsyncMock()()
        mock.create_autospec(self.send)()
        self.call = mock.AsyncMock()()
        self.other = mock.create_autospec(self.send)()

    async def test_started(self):
        async def wait():
            await asyncio.sleep(0)
        self.lazy = Lazy()
        self.started = wait()
        self.started.send(None)

    async def test_expected_warning(self):
        with self.assertWarnsRegex(RuntimeWarning, "never awaited"):
            asyncio.sleep(0)

    def test_thread(self):
        thread = threading.Thread(target=self.assertEqual, args=(1, 1))
        thread.start()
        thread.join()

class ThreadStillAddsAttributes(unittest.TestCase):
    def test_a(self):
        def work():
            for number in range(300000):
                setattr(self, f"seen{number}", number)
        sys.setswitchinterval(0.000001)
        threading.Thread(target=work, daemon=True).start()
        time.sleep(0.05)

class OtherThread(unittest.TestCase):
    def run_there(self, *task):
        thread = threading.Thread(target=task[0], args=task[1:])
        thread.start()
        thread.join()

    def test_failed_assertion(self):
        self.run_there(self.assertEqual, 1, 2)

    def test_error(self):
        self.run_there(int, "private_marker")

    def test_exit(self):
        self.run_there(exit, 3)

class SkipInside(unittest.TestCase):
    def test_all(self):
        for i in range(2):
            with self.subTest(i=i):
                self.skipTest("private_marker")

    def test_one_fails(self):
        for i in range(2):
            with self.subTest(i=i):
                if i:
                    self.skipTest("private_marker")
                self.assertEqual(i, 99)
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

    def test_a_test_whose_body_never_runs_is_not_a_pass(self):
        result = self.check(2, "all_skipped", "sample.NeverRuns")
        self.assertEqual(result["counts"], {"total": 5, "passed": 0, "failed": 0, "skipped": 5, "errors": 0})
        self.check(2, "all_skipped", "sample.NeverRunsInOwnRun")
        self.check(2, "all_skipped", "sample.NeverRunsBehindAnObject")
        self.check(2, "all_skipped", "sample.NeverRunsWithLoop")
        self.check(2, "all_skipped", "sample.NeverRunsWithoutAWarning")
        self.check(2, "all_skipped", "sample.NeverRunsWhileWarningsAreRecorded")
        self.check(2, "all_skipped", "sample.NeverRunsWithoutAWarningInALoop")
        names = ("Runs", "Awaited", "AwaitedByAnObject", "CalledByAnObject", "Bound", "TakesNoNewTests", "SetsItsOwnMethod", "LooksAtItself", "LooksAtItselfInALoop", "WarnsWithoutText")
        for name in names:
            with self.subTest(name):
                self.check(0, "observed_pass", f"sample.{name}.test_good")
                self.check(1, "test_failure", f"sample.{name}.test_bad")
        # Python 3.10 awaits what the decorated method returns. Later versions drop it.
        expected = (1, "test_failure") if sys.version_info < (3, 11) else (2, "all_skipped")
        self.check(*expected, "sample.Runs.test_bad_behind_a_decorator")

    def test_the_runner_loads_no_module_that_a_project_file_could_replace(self):
        (self.cwd / "quiet.py").write_text(
            "import sys, unittest\n"
            "class Quiet(unittest.TestCase):\n"
            "    def test_a(self):\n"
            "        self.assertEqual(1, 1)\n"
            "    def test_b(self):\n"
            "        self.assertEqual({'asyncio', 'concurrent', 'socket', 'string'} & set(sys.modules), set())\n",
            encoding="utf-8",
        )
        self.git("add", "quiet.py")
        self.check(0, "observed_pass", "quiet.Quiet")

    def test_a_coroutine_that_nothing_awaits_is_not_a_pass(self):
        result = self.check(2, "all_skipped", "sample.PartNeverRuns")
        self.assertEqual(result["counts"], {"total": 5, "passed": 0, "failed": 0, "skipped": 5, "errors": 0})
        result = self.check(2, "coverage_gap", "sample.PartNeverRuns", "sample.NothingMissed")
        self.assertEqual(result["counts"], {"total": 9, "passed": 4, "failed": 0, "skipped": 5, "errors": 0})
        self.check(0, "observed_pass", "sample.NothingMissed")
        # Python warns only once for each line unless it is told otherwise.
        self.check(2, "all_skipped", "sample.PartNeverRunsTwice")

    def test_a_coroutine_that_the_test_keeps_is_not_a_pass_either(self):
        self.check(2, "all_skipped", "sample.PartKept.test_from_setup")
        self.check(2, "all_skipped", "sample.PartKept.test_on_self")
        self.check(0, "observed_pass", "sample.ThreadStillAddsAttributes")

    def test_a_patched_asyncio_run_gives_the_same_answer_every_time(self):
        # A mock keeps the coroutine until the garbage collector comes. When that is depends on the other tests.
        self.check(0, "observed_pass", "sample.PatchedRun.test_kept")
        self.check(0, "observed_pass", "sample.PatchedRun.test_kept", "sample.CollectsGarbage")
        self.check(2, "coverage_gap", "sample.CollectsGarbage", "sample.PartNeverRuns.test_forgotten_run")
        self.check(2, "all_skipped", "sample.PatchedRun.test_dropped")
        self.check(0, "observed_pass", "sample.PatchedRun.test_closed")

    def test_warnings_stay_as_the_project_sets_them(self):
        (self.cwd / "strict.py").write_text(
            "import contextlib, gc, io, logging, threading, unittest, warnings\n"
            "warnings.filterwarnings('error', category=RuntimeWarning)\n"
            "BEFORE = warnings.filters[:], warnings.showwarning, gc.callbacks[:]\n"
            "class Strict(unittest.TestCase):\n"
            "    async def helper(self):\n"
            "        self.fail()\n"
            "    def test_raises(self):\n"
            "        with self.assertRaises(RuntimeWarning):\n"
            "            warnings.warn('private_marker', RuntimeWarning)\n"
            "    def test_error(self):\n"
            "        warnings.warn('private_marker', RuntimeWarning)\n"
            "    def test_forgotten(self):\n"
            "        self.helper()\n"
            "    def test_nothing_changed(self):\n"
            "        # scikit-learn reads the filters and hands them to its workers.\n"
            "        self.assertEqual(BEFORE, (warnings.filters, warnings.showwarning, gc.callbacks))\n"
            "    def test_shown(self):\n"
            "        with contextlib.redirect_stderr(io.StringIO()) as shown:\n"
            "            warnings.warn('use --color', FutureWarning)\n"
            "        self.assertIn('use --color', shown.getvalue())\n"
            "    def test_thread_shown(self):\n"
            "        with contextlib.redirect_stderr(io.StringIO()) as shown:\n"
            "            thread = threading.Thread(target=self.fail)\n"
            "            thread.start()\n"
            "            thread.join()\n"
            "        shown.getvalue().index('AssertionError')\n",
            encoding="utf-8",
        )
        (self.cwd / "logged.py").write_text(
            "import logging, unittest, warnings\n"
            "logging.captureWarnings(True)\n"
            "class Logged(unittest.TestCase):\n"
            "    def test_logged(self):\n"
            "        with self.assertLogs('py.warnings'):\n"
            "            warnings.warn('old name', FutureWarning)\n",
            encoding="utf-8",
        )
        (self.cwd / "hooks.py").write_text(
            "import threading, unittest, warnings\n"
            "def show(message, *args):\n"
            "    raise message\n"
            "def show_exception(args):\n"
            "    raise args.exc_value\n"
            "warnings.showwarning, threading.excepthook = show, show_exception\n"
            "class Hooks(unittest.TestCase):\n"
            "    async def helper(self):\n"
            "        self.fail('private_marker')\n"
            "    def test_forgotten(self):\n"
            "        self.helper()\n"
            "    def test_thread(self):\n"
            "        thread = threading.Thread(target=self.fail)\n"
            "        thread.start()\n"
            "        thread.join()\n",
            encoding="utf-8",
        )
        self.git("add", "strict.py", "logged.py", "hooks.py")
        self.check(0, "observed_pass", "strict.Strict.test_raises")
        self.check(2, "runner_errors", "strict.Strict.test_error")
        self.check(2, "all_skipped", "strict.Strict.test_forgotten")
        self.check(0, "observed_pass", "strict.Strict.test_nothing_changed")
        self.check(0, "observed_pass", "strict.Strict.test_shown")
        self.check(1, "test_failure", "strict.Strict.test_thread_shown")
        self.check(0, "observed_pass", "logged.Logged")
        self.check(2, "all_skipped", "hooks.Hooks.test_forgotten")
        self.check(1, "test_failure", "hooks.Hooks.test_thread")

    def test_an_event_before_the_first_test_counts_for_that_test(self):
        for others in ([], ["sample.Example.test_good"]):
            with self.subTest(others=others):
                result = self.check(1, "test_failure", *others, "sample.ThreadInSetUp")
                self.assertEqual((result["counts"]["passed"], result["counts"]["failed"]), (1 + len(others), 1))
                self.check(2, "coverage_gap" if others else "all_skipped", *others, "sample.CoroutineInSetUp")

    def test_an_exception_in_another_thread_counts_for_the_running_test(self):
        self.check(1, "test_failure", "sample.OtherThread.test_failed_assertion")
        self.check(2, "runner_errors", "sample.OtherThread.test_error")
        self.check(0, "observed_pass", "sample.OtherThread.test_exit")

    def test_a_skip_inside_a_subtest_belongs_to_its_test(self):
        result = self.check(2, "all_skipped", "sample.SkipInside.test_all")
        self.assertEqual(result["counts"], {"total": 1, "passed": 0, "failed": 0, "skipped": 1, "errors": 0})
        self.check(1, "test_failure", "sample.SkipInside.test_one_fails")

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
