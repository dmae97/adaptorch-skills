---
name: adaptorch-verify
description: Check a proposed fix against the current Git diff and fresh test evidence before claiming success. Use for completion checks, skipped or stale test results, 테스트 검증, and 변경 확인.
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
