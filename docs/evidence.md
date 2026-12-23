# Which tests support this change?

Use `tools/evidence.py` to check one supplied test observation against a second supplied snapshot. The classifier reads JSON locally and runs no tests or Git commands. Use Python 3.10+ in a checkout of this repository. Installing the Markdown skills alone does not install this script.

## Try it

Save this synthetic observation as `observation.json`. The repeated hex strings are placeholders for this example only.

~~~json
{
  "recorded": {
    "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "diff_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  },
  "current": {
    "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "diff_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  },
  "runner": "completed",
  "exit_code": 0,
  "counts": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "errors": 0},
  "requested_ids": ["shipping.standard"],
  "passed_ids": ["shipping.standard"]
}
~~~

~~~sh
python tools/evidence.py --input observation.json
~~~

Use `--input -` to read standard input. The example returns `pass`, `observed_pass`, scope `requested` and exit 0. Change the requested ID to `shipping.express` without changing the passed ID. The same successful command now yields `coverage_gap` with one missing case and exit 2.

## Recording a run

- Capture `recorded` just before the run and `current` after it. Use a full 40- or 64-character Git revision and the SHA-256 digest of the working changes, both in lowercase hex. If you want to pass the result to [the PR guard](pr-guard.md), take both snapshots with [`check_run.py --snapshot-only`](check-run.md), because the guard reports any other digest as `stale`. All-zero placeholders are rejected. Use the same base, diff encoding and set of inputs for both snapshots. Include relevant untracked files in your evidence. If the collector cannot represent an input, withhold the claim.
- Set `runner` to `completed`, `timeout`, `unavailable` or `error`. Use the actual integer `exit_code` from 0 to 255. Use `null` for an unknown exit code or unknown counts. A terminated runner that never finished should use `error` or `timeout`.
- Count each selected case once. `total` equals `passed + failed + skipped + errors`. Use `failed` for failed assertions, `errors` for execution problems and `skipped` for unexercised checks. Filtered tests are outside the selected population. Never count expected failures, retries, skips or unknown outcomes as passes. If the outcomes do not fit this model, supply `counts: null` and omit the ID fields.
- To check specific cases, set a nonempty `requested_ids` list before examining outcomes and supply `passed_ids` for **all** observed passes. The passed list length must equal `passed`. Both lists use distinct, case-sensitive aliases matching `[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}`. `requested_ids` accepts at most 1,000 entries. Avoid paths and personal identifiers. Omit both lists to limit the verdict to the observed run.
- Input is one UTF-8 JSON object (optional BOM accepted) up to 4 MiB. Unknown keys, duplicate keys, noninteger numbers and counters outside 0–1,000,000 are invalid.

For JUnit XML reports from `pytest`, `vitest`, `jest-junit`, `go-junit-report`, `cargo nextest`, Maven or Gradle, use [the JUnit XML adapter](junit-evidence.md) to produce and classify observations against Git snapshots.

## Reading the result

The first applicable rule determines the verdict. Output includes only fixed labels, aggregate counts and the number of requested IDs absent from the passing set. Missing IDs may have failed, been skipped or never been collected.

| Condition | Verdict | CLI exit |
| --- | --- | --- |
| Unreadable or invalid input | `invalid` | 2 |
| Different revision or diff digest | `inconclusive` with `stale` | 2 |
| Runner did not complete | `environment_error` | 2 |
| Missing counts or exit code | `inconclusive` | 2 |
| Execution errors present | `environment_error` | 2 |
| Failed assertion and nonzero exit | `fail` for the run | 1 |
| Failed assertion and zero exit | `inconclusive` with `contradictory_exit` | 2 |
| Empty run or every test skipped | `inconclusive` with `no_tests` or `all_skipped` | 2 |
| Other nonzero exit | `inconclusive` with `unexplained_exit` | 2 |
| Missing requested passes, or skips with no explicit scope | `inconclusive` with `coverage_gap` | 2 |
| Successful observation under these conditions | `pass` within the reported scope | 0 |

A requested-scope pass can coexist with unrelated skips. An assertion failure anywhere in the run prevents a pass even if the requested cases passed. Report the failure at run level without attributing it to a specific requested ID.

A caller can supply fabricated snapshots and counts. Matching snapshots cannot detect a change that was reverted during a run. The classifier cannot establish who ran the command, whether the assertions exercise the intended behavior, whether a repository is safe, or whether a release is approved.
