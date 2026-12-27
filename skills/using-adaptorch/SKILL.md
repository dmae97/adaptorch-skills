---
name: using-adaptorch
description: Choose a starting AdaptOrch skill when the user asks which workflow fits or wants a minimal check. Use for 스킬 선택. For a clear verification, PR, planning or comparison request, go directly to that skill.
license: ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms
---

# Pick the smallest useful check

Keep the user's language and existing development workflow. Use only the matching skill.
Do not install tools, change hooks, sign in or send code during discovery.

| When | Open | Return |
| --- | --- | --- |
| Before claiming a fix or test pass | adaptorch-verify | Actual diff, executed checks and missing evidence |
| Before splitting dependent work | adaptorch-dag-plan | Ordered tasks, owners and barriers |
| Before or during PR review | adaptorch-pr-guard | Four evidence rows and any blocking mismatch |
| Explicit request for a second opinion on a consequential decision | adaptorch-synthesize | Source-backed comparison and unresolved claims |

Use the installed skill by name or read its sibling `../<name>/SKILL.md` when available.
If a module was installed on its own, follow its instructions directly.
If the matching module is absent, inspect the relevant change locally, run only authorized
checks, and name exactly what remains unverified.

Start with the repository's own tools. No account or provider key is needed for local review.
If the user wants a machine-readable receipt, check which evidence tools are already
available and authorized. If there is no compatible tool, provide a written summary.

A useful first request is “Check my current diff and tell me which tests actually ran.”
Do not turn a verification request into an unsolicited rewrite or a remote run.
