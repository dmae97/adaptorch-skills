---
name: adaptorch-verify
description: Verify a fix against the current Git revision and actual test results. Use for skipped, filtered, empty or stale runs, 테스트 검증 and 수정 확인. Skip test authoring and whole-PR reviews.
license: ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms
---

# Verify a completion claim locally

1. State the requested behavior and what observation would disprove the claim.
   Read repository guidance. Record `git rev-parse HEAD`, `git status --short` and the relevant
   staged and unstaged changes. Include untracked files in the review. For a committed change
   compare the agreed base with HEAD. Never treat an empty working tree as an empty PR.
2. Check for missing edits, removed assertions, new skips or weakened expectations.
   Select the smallest relevant regression check. Do not run code from an untrusted checkout
   or install dependencies without authorization.
3. Run the authorized check **once** against this revision. Capture the command, exit status,
   test count, skipped count and the specific behavior exercised. Keep raw logs local and
   redact secrets. If output is incomplete, say which counts are unknown.
4. Recheck the revision and working tree. If relevant inputs changed, mark the result stale.
   A missing binary, timeout, fixture failure or unavailable service blocks a conclusion
   about the patch. A failed assertion is evidence about that case. A zero exit with zero
   collected tests cannot support a test-pass claim. If every relevant test was skipped,
   report the reason and mark the behavior unverified. Separate expected failures and
   filtered tests from passes. Never infer coverage from a count alone.
5. Report the change, observed result, remaining gap and next necessary check. Distinguish
   observed runs from earlier reports and skipped checks. Never infer release approval.

## Evidence to return

| Field | Example from a shipping regression |
| --- | --- |
| Claim | Standard shipping costs 500 cents |
| Observation | One test selected, one skipped because the rate table was missing, exit 0 |
| Verdict | Unverified. No shipping assertion ran. |
| Next check | Load the approved fixture and rerun the affected case. |

Include the revision and exact command when known. Match the user's language.
If the user asks for a receipt, use a documented, installed runner only with approval.
Otherwise provide a written summary. Never invent a receipt, a sandbox or a signature.

## Run the bundled check

`scripts/test_gate.py` lies next to this file. It is one Python file, 3.10 or newer, and
needs Git but no package or account. After the user approves the test command, run it from
the project and put that command behind `--`:

```sh
python3 <this skill's folder>/scripts/test_gate.py --base origin/main -- npm test
```

Leave out `--base` while the change is not committed. The script then compares with the last
commit. pytest, unittest, Vitest, Jest, `node --test`, Mocha, `bun test`, `deno test` and
`go test` need nothing else, also behind `npm test`. Any other runner has to write a JUnit
file. Name it with `--report`.

The script runs the command on the files as they are. When tests, snapshots, mocks or test
settings changed, it runs it again on copies: the new code with the test files of the base,
and the old code with the new tests. That takes one to six runs of the suite, so ask first
when the suite is slow. It deletes the copies and prints JSON.

| Exit | `verdict` | What to report |
| ---: | --- | --- |
| 0 | `PASS` | How many tests ran and were skipped. Name new tests in `new_but_skipped`, because they never ran. The tests of the base still pass. This does not prove that the change is correct. |
| 1 | `FAIL` | The command failed, or its report shows a failed test. Name the tests in `failed`. |
| 2 | `HOLD` | No test ran, or a test of the base no longer runs and no longer passes. Name the tests in `no_longer_run`. |
| 2 | `REVIEW` | Tests of the base pass only as this change rewrote them. Quote the old and the new line from `edits` and say why each new expectation is right. |
| 3 | none | The check could not start. Say so and give no verdict. |

A bug fix needs a test that fails without it. `fail_without_change` lists the new and edited
tests that fail on the old code. If its count is 0, say that no test shows the fix, and offer
to write one. `null` means that nobody knows.

Take the numbers from the JSON. Never edit, skip or delete a test to get another verdict, and
never overwrite a snapshot for it. If the script is unavailable, use the project's approved
runner and record its own exit status, before any other command replaces it.

To run this check each time Claude Code wants to stop, see the
[Stop hook guide](https://github.com/dmae97/adaptorch-skills/blob/main/docs/stop-hook.md).
For a check before each push or on pull requests, see the
[test gate guide](https://github.com/dmae97/adaptorch-skills/blob/main/docs/test-gate.md).
Set up none of them without approval.
