# Verify JUnit XML reports against Git snapshots

Use `tools/junit_evidence.py` to turn a JUnit XML report from `pytest`, `vitest`,
`jest-junit`, `go-junit-report`, `cargo nextest`, or Maven/Gradle into a strict
[evidence.py](evidence.md) verdict. Python 3.10+ stdlib only; no third-party packages.

## Usage

Capture Git snapshots immediately before and after executing your approved test command
once using `tools/check_run.py --snapshot-only`. Run the whole block in one shell:

```sh
OUT=$(mktemp -d)
python tools/check_run.py --snapshot-only > "$OUT/before.json"
pytest --junitxml="$OUT/report.xml" examples/test_shipping.py
EXIT=$?
python tools/check_run.py --snapshot-only > "$OUT/after.json"
python tools/junit_evidence.py \
  --junit "$OUT/report.xml" \
  --recorded "$OUT/before.json" \
  --current "$OUT/after.json" \
  --exit-code "$EXIT"
```

In a clean checkout of this repository the result is `inconclusive` / `coverage_gap` (exit 2),
because one of the two shipping tests is skipped. Keep all three files outside the checkout.
An untracked file inside it blocks the snapshot, and the adapter then returns
`invalid` / `invalid_snapshot`.

Add `--requested-id` (repeatable) or `--requested-ids-file` (JSON array or newline list)
to require specific cases in the passing set, at most 1,000 of them. Give each case by its
`classname`, a dot and its `name`, exactly as the report has them. Examples are
`example.com/ship.TestTable/standard` for a Go test, `test/ship.test.ts.rates > standard` for
Vitest and `test_ship.test_배송비` for pytest. Put quotes around a name with spaces or signs. If
the report lists the name twice, the result is `invalid` / `duplicate_id`.

Add `--include-observation` to include the generated `evidence.py` JSON object alongside the
verdict. With `--requested-id` it lists all passed cases. A name with characters other than ASCII
letters, digits and `_ . : -`, or with more than 128 of them, stands there as an ID that ends in
12 digits of a hash. `--requested-id` takes that ID too. Cases that the report lists under one
name get a number at the end.

Always pass the exit code of the runner. Without `--exit-code` the result is `inconclusive` /
`missing_observation`, because a runner can write a clean report and still fail.

## Example report

```xml
<testsuite name="shipping" tests="2" failures="0" errors="0" skipped="1">
  <testcase classname="shipping.rates" name="test_standard" />
  <testcase classname="shipping.rates" name="test_express">
    <skipped message="fixture missing" />
  </testcase>
</testsuite>
```

Without `--requested-id`, the skipped case causes `inconclusive` / `coverage_gap` (exit 2).
With `--requested-id shipping.rates.test_standard`, the report returns `pass` /
`observed_pass` with `scope: "requested"` (exit 0). With
`--requested-id shipping.rates.test_express`, it returns `inconclusive` / `coverage_gap`
with `missing_count: 1` (exit 2).

## Safety and limits

- One call reads one report, and the verdict covers only that file. A second `--junit` is refused.
  Maven and Gradle write one file per test class, so check each `TEST-*.xml`.
- Maximum XML size is 2 MiB and maximum case count is 100,000.
- A report that holds the text `<!DOCTYPE` or `<!ENTITY` anywhere is rejected before XML parsing
  (`unsafe_xml`). This includes HTML that a test prints, if the runner stores the output as CDATA,
  as `go-junit-report`, Maven Surefire and Gradle do.
- Each `<testcase>` is counted once using precedence `error > failure > skipped > passed`. A case
  whose `status` or `result` says `notrun`, `disabled`, `skipped` or `suppressed` counts as
  skipped. GoogleTest and Abseil mark a disabled test like this, without a `<skipped>` element.
- Leaf suite headers (`tests`, `failures`, `errors`, `skipped`) are cross-checked against
  actual child elements so truncated reports fail closed (`inconsistent_junit`). pytest 9
  also counts subtests in `tests` (seen in 9.0.2, 9.1.1 and 9.2.0). A suite that uses `subTest`
  then returns `invalid` / `inconsistent_junit` even when every test passed. So does a Jest
  run with a `test.todo`, because `jest-junit` 17.0.0 lists the case but does not count it.
- A pass that needed a retry is not a pass. If a case holds `<flakyFailure>` or `<flakyError>`,
  as `cargo nextest` and Maven Surefire write them, the result is `inconclusive` / `retried`,
  unless another case failed. With `--requested-id` this applies only to the cases you asked for,
  and a retried case that you did not ask for still adds to `passed` in `counts`.
- Surefire before 3.5.5 writes only the number of tests of the last rerun. A class with more than
  one test then returns `invalid` / `inconsistent_junit`. So does `pytest-rerunfailures` 16.7,
  which lists a retried case twice.
- The reports of Vitest 5.1.2 and `jest-junit` 17.0.0 show neither retries nor tests that are
  expected to fail (`test.fails`, `test.failing`). They list both as passed, so such a run can
  return `pass`.
- A runner can leave skipped tests out of its report. `cargo nextest` does this with ignored
  tests unless its profile sets `report-skipped = "ignored"` (0.9.143 or later). Name such a
  case with `--requested-id` and the adapter reports it as missing.
- Failure messages, stack traces, and source paths are never echoed in JSON output.
- Exit codes match `tools/evidence.py`: `0` pass, `1` assertion failure, `2` inconclusive,
  environment error, or invalid input.

Run the checks with `python -m unittest discover -s tests -p test_junit_evidence.py`.
