---
name: adaptorch-synthesize
description: Compare competing claims or design alternatives against supplied sources. Use for an evidence-based second opinion, 장애 원인 대조 or 설계안 비교. Skip shopping, generic summaries and routine verification.
license: ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms
---

# Compare claims with permission

First write down the decision, competing hypotheses, allowed sources and a test that
would distinguish them. Prefer the existing host and locally available evidence.
Keep private diffs, logs, credentials, tenant identifiers and personal data local.

Before any remote work confirm the user has authorized the destination, the exact
redacted data and the cost limit. If any is missing, provide a local comparison with
the remaining gap. Never request a provider key in chat or sign in automatically.

1. Inspect the connected server's advertised tools and input schemas. If available,
   use `adaptorch_host_orchestrate` in plan mode, follow its host protocol within the
   agreed budget, then synthesize the actual observations. Identify shared model
   provenance. One model producing several answers is one source.
2. On a compact connection with `adaptorch_run` and `adaptorch_get_run`, submit only
   the approved task once. Record its run ID. Retrieve that same run with bounded
   polling. Stop on an error, quota refusal, deadline or terminal state. A stopped
   wait may leave the server running. Never retry a submission to discover its status.
3. When `adaptorch_recheck_claim` is advertised and authorized, use the relevant
   original excerpt to check a disputed claim. Otherwise compare the claim directly
   to a permitted local source. Report missing sources and tool unavailability.
4. Return a table of claim, exact source location, supporting or conflicting evidence
   and unresolved risk. Identify which models actually contributed, if known.
   Agreement is not proof. Keep the final decision and release authority with the user.

## Optional local helper

If a reviewed checkout of [AdaptOrch Skills](https://github.com/dmae97/adaptorch-skills)
is available, run the offline provenance and claim-conflict analyzer on structured JSON:

```sh
python /path/to/adaptorch-skills/tools/synthesize.py --input claims.json
```

It collapses derived citations and repeated outputs from the same model into unique
provenance roots, classifies claims (`corroborated`, `single_source_supported`,
`secondary_only`, `model_only_unverified`, `contested`, `refuted_by_primary`,
`unsupported`), rejects provenance cycles, and flags competing hypotheses that still
lack a discriminating primary source. See the
[claim synthesis guide](https://github.com/dmae97/adaptorch-skills/blob/main/docs/synthesize.md).

