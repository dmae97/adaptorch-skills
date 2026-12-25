---
name: adaptorch-verify
description: Verify a fix against the current Git revision and actual test results. Use for skipped, filtered, empty or stale runs, 테스트 검증 and 수정 확인. Skip test authoring and whole-PR reviews.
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

## Run the old tests on the new code

This shows whether a run passes only because the change rewrote or hid a test. Do it when the
change touches tests, snapshots, mocks or test settings. It runs the project's tests once more,
so ask first. Everything happens in a copy next to the project.

1. Pick the base: `HEAD` while the change is not committed, else the commit where it starts, such
   as `git merge-base origin/main HEAD`. List what changed in the tests:
   `git diff --name-status <base> -- <test paths>`.
2. Make the copy with `git worktree add --detach ../<project>-old-tests HEAD`. If the change is not
   committed, apply it there: `git diff HEAD --binary | git -C ../<project>-old-tests apply --allow-empty`,
   and copy new files that Git does not track yet.
3. Put the tests of the base back in the copy:
   `git -C ../<project>-old-tests checkout <base> -- <test paths that exist in the base>`.
4. Run the same command in the copy with the dependencies that the project already has, such as its
   virtual environment or a link to its `node_modules`. When the copy cannot start, the comparison
   was not possible. Say so and draw no conclusion.
5. Compare test by test, not only the totals.
6. Remove the copy: `git worktree remove --force ../<project>-old-tests`.

| In the copy | In the project | What to report |
| --- | --- | --- |
| Tests of the base pass | Same tests pass | The old tests still hold. This does not prove that the change is correct. |
| A test of the base fails | It passes | The change rewrote it. Quote the old and the new line and say why the new expectation is right. |
| A test of the base fails | It is gone or skipped | The change hides a failing test. Name it. Do not call the change verified. |

A bug fix needs a test that fails without it. To check that, run the new test once in a copy of the
base. If it passes there too, say that no test shows the fix, and offer to write one.

Never edit, skip or delete a test to get another result, and never overwrite a snapshot for it.

The [test gate](https://github.com/dmae97/adaptorch-skills/blob/main/docs/test-gate.md) in the
project's repository does this comparison by itself. Do not install it without approval.
