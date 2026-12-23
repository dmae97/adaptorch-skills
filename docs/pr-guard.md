# Inspect a local diff without uploading source

Use `tools/pr_guard.py` for a read-only, zero-API-key structural review of a Git diff.
It uses only Python 3.10+ stdlib and safe Git plumbing (`--no-optional-locks`,
`core.fsmonitor=false`, `core.quotepath=false`, `--no-pager`).

## Usage

Compare the current branch against its merge base with `origin/main`:

```sh
python tools/pr_guard.py --repo . --base origin/main
```

Compare your tracked files on disk with `HEAD`. New files that you have not added are only counted:

```sh
python tools/pr_guard.py --repo . --working-tree
```

Use both options to compare the merge base with your tracked files on disk. Without either option
the last commit is compared with the one before it, or with an empty tree if it is the first, and
`diff-integrity` warns.

With `--working-tree` the check also looks for keys and sensitive files in the staged versions,
because `git commit` takes those. With both options it looks in the last commit too. The line
counts are always those of your files on disk.

The check does not read each commit. A key that one commit adds and a later commit removes is not
reported, although it stays in the branch history. Replace every key that was ever committed.

Cross-check an existing [evidence observation](evidence.md) against `HEAD` and your files. Save
only the nested `observation` object of [`check_run.py`](check-run.md), outside the project,
because an untracked file prevents the comparison:

```sh
python tools/check_run.py --include-observation examples.test_shipping.WithRates \
  | python -c "import json, sys; json.dump(json.load(sys.stdin)['observation'], sys.stdout)" > ../obs.json
python tools/pr_guard.py --repo . --base origin/main --evidence ../obs.json
```

Useful flags:

- `--max-pr-size off|S|M|L|XL` — block diffs at or above a size bucket (`XS <= 10`,
  `S <= 100`, `M <= 300`, `L <= 800`, `XL > 800`).
- `--fail-on-zero-tests` — block when source files change with 0 test files touched. Every changed
  file that is not a test, a document, a CI file, a lockfile, a submodule or a binary file counts
  as source, so a change to `package.json` or a `Dockerfile` alone blocks too.
- `--no-fail-on-secrets` — warn instead of blocking on secret alerts.
- `--include-paths` — include relative file paths and at most 50 finding locations for private
  local review. A location with `"version": "staged"` or `"version": "committed"` is in that
  version and not in your file on disk. The default output has no file paths. It still holds the
  name you gave to `--base` and the full commit ID.

## Structural checks and topology

The advisor runs 7 transparent structural checks. A moved or renamed file counts under both names:
the old one with all its lines removed, the new one with the lines that differ.

1. `secret-hygiene` — credential regex scan on added lines plus any change to a sensitive file, deletion and renaming included: `.env` and `.env.*`, key and keystore files (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, and `id_rsa` and `id_ed25519`, also with an extension such as `id_rsa.pub`), `.npmrc`, `.pypirc`, `.netrc`, `credentials.json`, `service-account*.json`, and `*secrets*` or `*credentials*` files that end in `.yml`, `.yaml`, `.json`, `.toml` or `.ini`, except workflow files. Templates pass by name, and their added lines are scanned: `.env.example` or `.env.local.example`, and the same with `sample`, `template`, `dist`, `schema` or `defaults` at the end. A database address passes when its password has fewer than 8 characters, or is a plain variable, such as `${DB_PASSWORD}`, or a placeholder, such as `<password>`, `YOUR_PASSWORD` or `********`. A variable with a default, such as `${DB_PASSWORD:-secret}`, is reported, because the default can be a real password. The rule does not see a default that is written with spaces.
2. `diff-scope` — PR size bucket and optional `--max-pr-size` gate.
3. `test-coverage-touch` — warns when source files change with no test files touched, or when test files lose more lines than they gain while source lines are added or edited. A renamed test file can warn although nothing was lost, because a test runner may not collect it under the new name. A test file is known by its path: any file in a folder named `test`, `tests`, `__tests__`, `spec` or `specs` (a README too), or a name like `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `tests.py` or `test.js`. A source file with such a name counts as a test too. Files that end in `.txt` count as documents, `requirements.txt` too.
4. `ci-workflow-touch` — warns on edits of `.github/workflows/*.yml`, `action.yml`, `.gitlab-ci.yml`, `.circleci/config.yml` (also with the ending `.yaml`) and `Jenkinsfile`. Files of other CI systems, such as `azure-pipelines.yml`, count as source.
5. `module-blast-radius` — counts the top folders of the changed files, without tests and documents, and warns at three or more. Below `src/`, `packages/`, `apps/`, `lib/` and `services/` it counts the next folder. Files in the project root count only if there is no other folder.
6. `diff-integrity` — warns on shallow clones, a base without a common commit, diffs exceeding the 4 MiB scan cap, untracked files in working-tree mode, and when only the last commit was read. In a clone that holds only the last commit, a run without options stops with `shallow_clone`, because there is nothing to compare with. Without a warning it gives the number of binary files it did not read. `counts.binary_files` always holds that number. Git treats UTF-16 text as binary too.
7. `execution-evidence` — classifies supplied `--evidence` via `tools/evidence.py`. A revision other than `HEAD` is `stale`. A failure recorded for `HEAD` blocks, even if you changed the files since. Errors, timeouts and skipped tests only warn. A recorded pass counts only if its `diff_sha256` is also the one that [`check_run.py --snapshot-only`](check-run.md) gives for your files now. Otherwise the check warns with `stale`, with `uncommitted` if your files differ from `HEAD` and you did not add `--working-tree`, or with the reason that prevented the snapshot, such as `untracked`. The digest covers the Git index and file permissions, so record the run after `git add`. A run recorded on another machine can be `stale` too.

It recommends one review topology (`SINGLE_PASS`, `SEQUENTIAL_CHECKLIST`,
`PARALLEL_MODULE_SPLIT`, or `ESCALATE_GUARD`), emits the four summary rows (`changed_files`,
`test_files`, `sensitive_files_count`, `execution_evidence`), and seals the JSON body with
a canonical SHA-256 `receipt_sha256` (`schema_version: "adaptorch.skills-pr-guard/v1"`,
`zero_source: true`, `is_correctness_proof: false`, `release_authorized: false`).

`sensitive_files_count` is wider than `secret-hygiene`. It also counts paths about logins, payments,
migrations and deployment, such as `auth/`, `billing/`, `migrations/` or `terraform/`. They need a
closer look but raise no alert.

## Exit codes and limits

- Exit `0`: no blocking guard findings (`status: "OK"`).
- Exit `1`: one or more blocking findings (`status: "BLOCKED"`).
- Exit `2`: invalid arguments, unsafe Git ref, no earlier commit in a shallow clone, or Git/read
  error.
- `--base` takes ASCII letters, digits and `_ . / ~ ^ -`. For a branch with another character
  in its name, pass the commit ID.
- This helper checks diff structure only. It does not prove semantic correctness, detect
  all secrets, execute repository code, or authorize merge or release.

Run the checks with `python -m unittest discover -s tests -p test_pr_guard.py`.
