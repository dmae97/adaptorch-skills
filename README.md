# AdaptOrch Skills

**Your agent says the tests passed. Which assertions actually ran?**

[한국어](README.ko.md) · [Try the example](#reproduce-it) · [Your test runner](#it-is-not-only-unittest) · [Codex workflow](docs/codex.md) · [Report a missed check](CONTRIBUTING.md)

![Two Python unittest commands exit 0. MissingRates skips the test. WithRates checks the 500-cent shipping rate.](docs/shipping.svg)

AdaptOrch Skills are five Agent Skills for Codex, Cursor and Claude Code. Start with [adaptorch-verify](skills/adaptorch-verify/SKILL.md). It asks your agent to tie "tests passed" to the current Git change, the command it ran, what was skipped and what is still unchecked. You need no AdaptOrch account, API key or MCP server.

## Install one skill

Run this in your project. You need Node.js 22.20 or newer.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

Choose your agent when prompted, or add `-a codex`, `-a cursor` or `-a claude-code`. Then ask in a trusted checkout:

> Use adaptorch-verify on my current change. Run the relevant local tests once. Tell me what passed, what was skipped, and what evidence is still missing.

To see all five skills first, run `npx skills add dmae97/adaptorch-skills --list`. We installed this skill with `skills@1.11.0` and `skills@1.12.2`.

## Reproduce it

You need Git and Python 3.10 or newer. Use `python3` if that is how Python is installed.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

Both commands exit 0. The first reports `OK (skipped=1)` because the rate table is missing. The second runs the same test with rates and checks that standard shipping costs 500 cents.

**A useful answer from the agent**

> The first run skipped the only test. Once the rate table was supplied, the standard-rate check passed. Express shipping remains untested.

### Now make it wrong by one cent

The [second example](examples/one_cent.py) adds a one-cent bug in memory while each command runs. Your checkout stays unchanged.

```sh
python -m examples.one_cent -v MissingRates
python -m examples.one_cent -v WithRates
```

| Same bug, different fixture | Exit | Evidence |
| --- | --- | --- |
| No rates available | 0 | `OK (skipped=1)` even with the bug |
| Rates loaded | 1 | `AssertionError: 501 != 500` |

The second failure is intentional. Ask your agent which run could catch the bug and why. [CI](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml) checks all four outcomes. This measures the test runner. Agent answers can vary.

## It is not only unittest

We gave eight runners one test with a failing assertion and marked it as skipped.

| Runner | What it prints | Exit |
| --- | --- | ---: |
| `python -m unittest` (Python 3.13.18) | `OK (skipped=1)` | 0 |
| pytest 9.1.1 | `1 skipped` | 0 |
| Jest 30.5.2 | `Tests: 1 skipped, 1 total` | 0 |
| Vitest 5.1.2 | `Tests 1 skipped (1)` | 0 |
| Mocha 12.0.3 | `0 passing`, `1 pending` | 0 |
| `node --test` (Node.js 22.24.0) | `pass 0`, `skipped 1` | 0 |
| `go test` (Go 1.27.5) | `ok` | 0 |
| `cargo test` (Cargo 1.97.0) | `test result: ok. 0 passed; 0 failed; 1 ignored` | 0 |

This is normal behavior. Exit code 0 means that nothing failed. It does not mean that anything was checked. [The test files, commands and ways to surface a skip](docs/skipped-runs.md) are written down, checked on Linux on 22 December 2026.

## Pick the right skill

| When you need to… | Skill | What you get back |
| --- | --- | --- |
| Confirm a fix | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | Revision, command, outcome, skips and the remaining gap |
| Review a pull request | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | Changed files, test edits, sensitive paths and proof of execution |
| Split work across agents | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | Parallel tasks, shared files and integration order |
| Compare two explanations | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | Sources, conflicting evidence and the open question |
| Decide where to start | [using-adaptorch](skills/using-adaptorch/SKILL.md) | The smallest check that answers your question |

Install all five with `npx skills add dmae97/adaptorch-skills`.

## When to use something else

- **You want a check on every pull request, with no agent involved.** Use the [AdaptOrch PR Guard](https://github.com/dmae97/adaptorch-action) GitHub Action. It warns when source changes without tests or when test files shrink.
- **You want new tests.** These skills check evidence. They do not write tests.
- **You want proof that the code is correct.** A passing assertion covers one case. No skill can turn that into a guarantee.
- **You want a sandbox.** Your tests run with your agent's permissions.

## Optional local tools

The skills are plain Markdown and work without these. For a machine-readable verdict, clone this repository and run the Python 3.10+ tools. They use only the standard library.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

The first command returns `pass`. The second returns `inconclusive` with the reason `all_skipped` and exits 2.

| Question | Tool |
| --- | --- |
| Did the selected unittest cases run, and did the code stay the same meanwhile? | [`check_run.py`](docs/check-run.md) |
| What does this JUnit XML from pytest, Vitest, Jest, Go or Cargo support? | [`junit_evidence.py`](docs/junit-evidence.md) |
| Does an earlier or CI result still match this revision? | [`evidence.py`](docs/evidence.md) |
| Does my local diff touch tests, workflows or credential patterns? | [`pr_guard.py`](docs/pr-guard.md) |
| Which tasks can agents edit at the same time? | [`plan.py`](docs/plan.md) |
| Do two explanations rest on independent sources? | [`synthesize.py`](docs/synthesize.md) |

Choosing a skill by its description was tried on [30 example requests](docs/selection.md). Agents can also read the [JSON catalog](catalog.json) or [`llms.txt`](llms.txt).

## What runs where

- **Installing** copies skill instructions and display metadata. It adds no hooks, workflows or remote connections. The installer and your agent have their own network and data settings.
- **Checking** uses your repository's test runner with your agent's existing permissions. Project tests can read files and use the network, so use it in checkouts you trust. A written summary is not independent proof.
- **Remote work is optional.** Only `adaptorch-synthesize` can use an [AdaptOrch](https://adaptorch.com/?utm_source=adaptorch-skills&utm_medium=readme&utm_campaign=skills) connection you already have, after you approve the destination, data and budget. `adaptorch-pr-guard` may offer once to add the read-only GitHub Action.

## Seen a green run that checked nothing?

[Send a minimal example](CONTRIBUTING.md). The runner version and a redacted summary are enough.

[Installation and use license](LICENSE): free to install and use for personal and internal business work. Please link to this repository instead of redistributing its files.
