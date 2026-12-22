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

- Maximum XML size is 2 MiB and maximum case count is 100,000.
- `<!DOCTYPE` and `<!ENTITY` declarations are rejected before XML parsing (`unsafe_xml`).
- Each `<testcase>` is counted once using precedence `error > failure > skipped > passed`.
- Leaf suite headers (`tests`, `failures`, `errors`, `skipped`) are cross-checked against
  actual child elements so truncated reports fail closed (`inconsistent_junit`). pytest 9
  also counts subtests in `tests` (seen in 9.0.2, 9.1.1 and 9.2.0). A suite that uses `subTest`
  then returns `invalid` / `inconsistent_junit` even when every test passed.
- A runner can leave skipped tests out of its report. `cargo nextest` does this with ignored
  tests unless its profile sets `report-skipped = "ignored"` (0.9.143 or later). Name such a
  case with `--requested-id` and the adapter reports it as missing.
- Failure messages, stack traces, and source paths are never echoed in JSON output.
- Exit codes match `tools/evidence.py`: `0` pass, `1` assertion failure, `2` inconclusive,
  environment error, or invalid input.

Run the checks with `python -m unittest discover -s tests -p test_junit_evidence.py`.
