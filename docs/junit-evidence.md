# Verify JUnit XML reports against Git snapshots

Use `tools/junit_evidence.py` to turn a JUnit XML report from `pytest`, `vitest`,
`jest-junit`, `go-junit-report`, `cargo nextest`, or Maven/Gradle into a strict
[evidence.py](evidence.md) verdict. Python 3.10+ stdlib only; no third-party packages.

## Usage

Capture Git snapshots immediately before and after executing your approved test command
once using `tools/check_run.py --snapshot-only`:

```sh
python tools/check_run.py --snapshot-only > before.json
pytest --junitxml=report.xml
EXIT=$?
python tools/check_run.py --snapshot-only > after.json
python tools/junit_evidence.py \
  --junit report.xml \
  --recorded before.json \
  --current after.json \
  --exit-code "$EXIT"
```

Add `--requested-id` (repeatable) or `--requested-ids-file` (JSON array or newline list)
to require specific case IDs in the passing set. Add `--include-observation` to include
the generated `evidence.py` JSON object alongside the verdict.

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

- Maximum XML size is 2 MiB, maximum nesting depth is 64, and maximum case count is 100,000.
- `<!DOCTYPE` and `<!ENTITY` declarations are rejected before XML parsing (`unsafe_xml`).
- XML namespaces (such as `xmlns="..."`) are stripped cleanly to local element tags.
- One call reads one report, and the verdict covers only that file. A second `--junit` is refused.
- Each `<testcase>` is counted once using precedence `error > failure > skipped > passed`. A case
  whose `status` or `result` says `notrun`, `disabled`, `skipped` or `suppressed` counts as
  skipped. GoogleTest and Abseil mark a disabled test like this, without a `<skipped>` element.
- A pass that needed a retry is not a pass. If a case holds `<flakyFailure>` or `<flakyError>`,
  as `cargo nextest` and Maven Surefire write them, the result is `inconclusive` / `retried`,
  unless another case failed. With `--requested-id` this applies only to the cases you asked for.
- Leaf suite headers (`tests`, `failures`, `errors`, `skipped`) must match exact case counts or element counts so truncated or inflated reports fail closed (`inconsistent_junit`).
- Suites with more than 1,000 passing cases still support `--requested-id` verification (bounded `requested_ids` up to 1,000).
- Failure messages, stack traces, and source paths are never echoed in JSON output.
- Exit codes match `tools/evidence.py`: `0` pass, `1` assertion failure, `2` inconclusive,
  environment error, or invalid input.

Run the checks with `python -m unittest discover -s tests -p test_junit_evidence.py`.
