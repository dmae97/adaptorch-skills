# Check a trusted unittest run against Git

Run a specific Python test inside a trusted Git repository and return a JSON verdict. Python 3.10+ and Git are required. The adapter invokes the selected project code with your permissions. It does not sandbox the process, install dependencies, upload reports or request a provider key.

## Try it in a clean clone

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
```

The first run checks the shipping rate and exits 0. The second skips the only case and exits 2. The adapter checks reported unittest outcomes. It cannot tell whether an arbitrary assertion is strong enough.

For your own trusted project, run the adapter by absolute path **from that project's working directory** using a Python environment with your dependencies. Supply 1–64 dotted module, class or method names. Run the helper once in place of a second test execution.

```sh
python /path/to/adaptorch-skills/tools/check_run.py --timeout 90 tests.test_orders.OrderTests
```

| Exit | Meaning |
| ---: | --- |
| 0 | Observed tests passed on a matching pair of Git snapshots. |
| 1 | An assertion failed. |
| 2 | Evidence is incomplete, stale or invalid, or the environment prevented a decision. Inspect `verdict` and `reason`. |

## Evidence and privacy

The default output contains only aggregate counts and status fields. For local audit, put `--include-observation` before the optional timeout. The additional `observation` object contains Git identities, fingerprints, runner state and counts. Save output outside the project. Private revision identifiers can be sensitive.

```sh
python tools/check_run.py --include-observation examples.test_shipping.WithRates
python tools/check_run.py --snapshot-only
```

Flags (`--include-observation`, `--timeout N`, `--timeout=N`) may appear in any order
before the test selectors. Duplicate or overlapping selectors (for example, naming both
a test class and one of its methods) are rejected with exit 2 so counts cannot be
inflated. Error JSON uses sorted keys matching normal output.

Use `--snapshot-only` before and after an external test runner (such as `pytest`,
`vitest`, `jest`, `go test`, or `cargo nextest`) to feed the recorded and current
snapshots into [the JUnit XML adapter](junit-evidence.md).

Pass only the nested observation to [the evaluator](evidence.md) to reproduce the decision against those recorded inputs. Replaying those inputs cannot check the present checkout or identify a trusted issuer. A missing observation means the adapter could not capture a valid pair.

## Limits

- Each snapshot reads HEAD, the Git index, tracked paths, file modes and actual tracked file bytes. The `diff_sha256` field is a local state fingerprint, not the digest of a textual diff. A change reverted between samples can be invisible.
- Untracked non-ignored files, conflicts, unsupported entries such as symbolic links (including symlinked parent directories or paths where a parent directory was replaced by a file) or submodules, and snapshots over 512 MiB of tracked content prevent a pass. Files are opened without following symlinks and verified via `fstat`. Do not stage or discard unrelated work to make the check succeed.
- Ignored dependencies, external services and environment settings can affect results. The adapter does not capture them. It suppresses test stdout and stderr, but the tests themselves can read data, write files or contact services.
- The worker uses an isolated Python import path plus the current directory. Timeout is 60 seconds by default, selectable from 1 to 600 seconds for the test process. Git reads have separate limits. A timeout does not prove subprocesses or remote requests stopped.
- Multiple failing `subTest` assertions inside one case are collapsed to one case-level failure (`test_failure`, exit 1). A `SkipTest` raised in `setUpClass`/`setUpModule` marks the unexecuted cases as skipped (`all_skipped` or `coverage_gap`, exit 2). Fixture errors (`setUpClass`/`tearDownClass`), empty selections, and unexpected successes never produce a pass. A passing check is never merge or deployment authority.
- A test whose body never runs counts as skipped: an `async def` test in a plain `unittest.TestCase`, a test with `yield`, or a test method that returns a coroutine or generator that nothing starts.
- A coroutine that nothing awaits makes the test count as skipped, for example an async helper that was called without `await`. Calls to an `AsyncMock` are left out, and so is a coroutine whose warning the test records, as `assertWarns` does. The adapter does not see a coroutine that something else still holds, such as a list or a mock.
- An exception that ends another thread counts for the test that is running at that moment, a failed assertion as a failure and anything else as an error. Join your threads: the adapter does not see one that ends after the last test, nor an exception that only a future or a background task holds.
