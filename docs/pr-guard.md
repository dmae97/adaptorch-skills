# Inspect a local diff without uploading source

Use `tools/pr_guard.py` for a read-only, zero-API-key structural review of a Git diff.
It uses only Python 3.10+ stdlib and safe Git plumbing (`--no-optional-locks`,
`core.fsmonitor=false`, `core.quotepath=false`, `--no-pager`).

## Usage

Compare the current branch against its merge base with `origin/main`:

```sh
python tools/pr_guard.py --repo . --base origin/main
```

Inspect uncommitted changes (staged, unstaged, and untracked count):

```sh
python tools/pr_guard.py --repo . --working-tree
```

With `--working-tree` the check also looks for keys and sensitive files in the staged versions,
because `git commit` takes those. Add `--base` to compare with the merge base and to look in the
commits' last version too. The check does not read each commit: a key that one commit adds and a
later one removes stays in the history and is not reported.

Cross-check an existing [evidence observation](evidence.md) against `HEAD`:

```sh
python tools/pr_guard.py --repo . --base origin/main --evidence obs.json
```

Useful flags:

- `--max-pr-size off|S|M|L|XL` — block diffs at or above a size bucket (`XS <= 10`,
  `S <= 100`, `M <= 300`, `L <= 800`, `XL > 800`).
- `--fail-on-zero-tests` — block when non-test source files change with 0 test files touched.
- `--no-fail-on-secrets` — warn instead of blocking on secret alerts.
- `--include-paths` — include relative file paths and secret finding locations for private
  local review (omitted by default so JSON output is safe to share).

## Structural checks and topology

The advisor runs 7 transparent structural checks. A moved or renamed file counts under both names:
the old one with all its lines removed, the new one with the lines that differ.

1. `secret-hygiene` — open-source credential regex scan (19 vendor rules) plus context-aware quoted/unquoted/Base64 high-entropy detection on added lines and sensitive file names (`.env`, `*.pem`, `*.key`, `*secrets*`, `*credentials*`). Workflow files and templates such as `.env.example` pass by name, and their added lines are scanned. A database address passes when its password is a plain variable, such as `${DB_PASSWORD}`, or a placeholder. One with a default, such as `${DB_PASSWORD:-secret}`, is reported.
2. `diff-scope` — PR size bucket and optional `--max-pr-size` gate.
3. `test-coverage-touch` — warns when source files change with no test files touched or with net test-line deletions alongside source edits (also escalates `SINGLE_PASS` to `SEQUENTIAL_CHECKLIST`).
4. `ci-workflow-touch` — warns on `.github/workflows/*.yml`, `action.yml`, and CI config edits plus 6 stateful YAML supply-chain hazard rules (`workflow-pull-request-target`, `workflow-write-all-permissions`, `workflow-broad-write-permission`, `workflow-pr-target-head-checkout`, `workflow-unpinned-mutable-ref`, `workflow-script-injection`), elevating risk to `HIGH` when hazards are found.
5. `module-blast-radius` — counts distinct code modules across all changed files.
6. `diff-integrity` — warns on shallow clones, diffs exceeding the 4 MiB scan cap, untracked files in working-tree mode, and runs without a base, which read only the last commit (and escalates shallow/truncated diffs from `SINGLE_PASS`).
7. `execution-evidence` — classifies supplied `--evidence` via `tools/evidence.py`, flags `stale` if `recorded` or `current` differs from `HEAD`, and checks live `check_run` snapshot `diff_sha256` when inspecting a working tree or dirty checkout.

It recommends one review topology (`SINGLE_PASS`, `SEQUENTIAL_CHECKLIST`,
`PARALLEL_MODULE_SPLIT`, or `ESCALATE_GUARD`), emits the four summary rows (`changed_files`,
`test_files`, `sensitive_files_count`, `execution_evidence`), and seals the JSON body with
a canonical SHA-256 `receipt_sha256` (`schema_version: "adaptorch.skills-pr-guard/v1"`,
`zero_source: true`, `is_correctness_proof: false`, `release_authorized: false`).

## Exit codes and limits

- Exit `0`: no blocking guard findings (`status: "OK"`).
- Exit `1`: one or more blocking findings (`status: "BLOCKED"`).
- Exit `2`: invalid arguments, unsafe Git ref, or Git/read error.
- This helper checks diff structure only. It does not prove semantic correctness, detect
  all secrets, execute repository code, or authorize merge or release.

Run the checks with `python -m unittest discover -s tests -p test_pr_guard.py`.
