# Eight test runners, one skipped test, exit code 0

An agent runs your tests, sees exit code 0 and reports that they passed. What does that code say when the only test was skipped?

We gave eight runners one test each. Every test contains a check that must fail, because 501 is not 500, and every test is marked as skipped. All eight runners exited 0.

| Runner | Command | Summary line | Exit |
| --- | --- | --- | ---: |
| unittest, Python 3.13.18 | `python -m examples.one_cent MissingRates` | `OK (skipped=1)` | 0 |
| pytest 9.1.1 | `python -m pytest test_ship.py` | `1 skipped` | 0 |
| Jest 30.5.2 | `npx jest` | `Tests: 1 skipped, 1 total` | 0 |
| Vitest 5.1.2 | `npx vitest run` | `Tests 1 skipped (1)` | 0 |
| Mocha 12.0.3 | `npx mocha ship.cjs` | `0 passing`, `1 pending` | 0 |
| Node.js 22.24.0 | `node --test` | `pass 0`, `skipped 1` | 0 |
| Go 1.27.5 | `go test ./...` | `ok` | 0 |
| Cargo 1.97.0 | `cargo test` | `test result: ok. 0 passed; 0 failed; 1 ignored` | 0 |

We ran them with default settings in a Linux container on 22 December 2026. The unittest row uses the [one-cent example](../examples/one_cent.py) from this repository. It puts a one-cent bug into the shipping function, and the test that would catch it is skipped because the rate table is missing.

## This is by design

A skip is not a failure, so the runners are right to exit 0. CPython settled the question on purpose. Since Python 3.12 `unittest` exits 5 when it finds no tests at all. In 3.12.0 and 3.12.1 that also hit some runs in which every test was skipped. A fix in 3.12.2 restored exit 0 for them, because a suite with skipped tests ["was correctly discovered"](https://github.com/python/cpython/pull/113856).

So exit code 0 means that nothing failed. To learn whether anything was checked, read the counts.

## Make the skip visible

We checked each of these on the same tests.

| Runner | How to see it or reject it |
| --- | --- |
| unittest | `-v` prints the skip reason next to the test name. |
| pytest | `-rs` prints the reason. `--junitxml=report.xml` records `skipped="1"`. |
| Jest | `--json` reports `numPassedTests: 0` and `numPendingTests: 1`. |
| Vitest | `--reporter=junit --outputFile=report.xml` records `skipped="1"`. |
| Mocha | `--forbid-pending` turns the skip into a failure and exits 1. |
| Node.js | `--test-reporter=tap` prints `# SKIP` with the reason. |
| Go | `-v` prints `--- SKIP`. `-json` emits a `skip` event. |
| Cargo | `cargo test -- --include-ignored` runs the test. It then fails and exits 101. |

If the runner's JUnit XML lists the skipped case, the [JUnit adapter](junit-evidence.md) in this repository reports `inconclusive` instead of a pass. The reports from pytest, Vitest, jest-junit and go-junit-report do. `cargo nextest` leaves ignored tests out by default. From 0.9.143 on, `report-skipped = "ignored"` in the `junit` section of its profile lists them. In older versions, name the case with `--requested-id`. To have your coding agent do this reading for you, install [adaptorch-verify](../skills/adaptorch-verify/SKILL.md).

## The test files

Save each file in its own empty directory, because Jest, Vitest and `node --test` pick up each other's files. Install the npm runners there with `npm install jest@30.5.2`, `npm install vitest@5.1.2` or `npm install mocha@12.0.3`. Go also needs `go mod init skips`, and Rust needs `cargo init --lib` before you replace `src/lib.rs`.

pytest, `test_ship.py`

```python
import pytest


@pytest.mark.skip(reason="rate table missing")
def test_standard_shipping():
    assert 501 == 500
```

Jest, `ship.test.js`

```js
test.skip('standard shipping is 500 cents', () => { expect(501).toBe(500) })
```

Vitest, `ship.spec.mjs`

```js
import { test, expect } from 'vitest'
test.skip('standard shipping is 500 cents', () => { expect(501).toBe(500) })
```

Mocha, `ship.cjs`

```js
const assert = require('node:assert')
it.skip('standard shipping is 500 cents', () => { assert.equal(501, 500) })
```

Node.js, `ship.test.mjs`

```js
import test from 'node:test'
import assert from 'node:assert'
test('standard shipping is 500 cents', { skip: 'rate table missing' }, () => { assert.equal(501, 500) })
```

Go, `ship_test.go`

```go
package skips

import "testing"

func TestStandardShipping(t *testing.T) {
	t.Skip("rate table missing")
	if 501 != 500 {
		t.Fatal("wrong")
	}
}
```

Rust, `src/lib.rs`

```rust
#[cfg(test)]
mod tests {
    #[test]
    #[ignore = "rate table missing"]
    fn standard_shipping() {
        assert_eq!(501, 500);
    }
}
```

Does your runner behave differently? [Tell us the runner and version](../CONTRIBUTING.md).
