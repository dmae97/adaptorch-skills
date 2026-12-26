# AdaptOrch Skills

**Your agent says the tests passed. Did it fix the code, or the tests?**

[한국어](README.ko.md) · [Test gate](docs/test-gate.md) · [Stop hook](docs/stop-hook.md) · [Codex workflow](docs/codex.md) · [Skill catalog](catalog.json) · [Report a missed check](CONTRIBUTING.md)

![python -m unittest says OK. The gate says REVIEW and shows the old and the new line of the rewritten test.](docs/test-gate.svg)

The picture shows what this command prints. It needs Git, Python 3.10+ and [uv](https://docs.astral.sh/uv/), and no account or API key:

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --demo
```

Leave out `--demo` to judge your own change. The gate finds the base and the test command, or you name them:

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --base origin/main -- npm test
```

It answers three questions that an exit code of 0 leaves open:

| Question | How it finds out |
| --- | --- |
| Did the tests run at all? | It reads the outcome of each test. A run that skipped every test is no pass. |
| Did the change hide, skip or rewrite a test that would otherwise fail? | It runs the same command on the new code with the test files, snapshots and mocks of the base, and compares test by test. |
| Do the new tests show what the change does? | It runs the new and edited tests on the old code and counts those that fail there. |

pytest, unittest, Vitest, Jest, `node --test`, Mocha, Bun, Deno and Go need no setup, also behind `npm test`. For any other runner, or when the gate says that the command left no test report, name the JUnit file with `--report`. [How it works, what we measured and what it misses](docs/test-gate.md)

## Use it where you need it

| Where | How |
| --- | --- |
| In your coding agent | [Install the skill](#install-one-skill) `adaptorch-verify`. The gate comes with it |
| Before each push | Add the [pre-commit hook](docs/test-gate.md#before-each-push) |
| When Claude Code wants to stop | Add the [Stop hook](docs/stop-hook.md) |
| On pull requests | Turn on `test-gate` in the [GitHub Action](https://github.com/dmae97/adaptorch-action) |

## Install one skill

Run this in your project with Node.js 22.20 or newer. Choose the target agent when prompted. The command names the version of the installer that our CI tests.

```sh
npx skills@1.11.0 add dmae97/adaptorch-skills --skill adaptorch-verify
```

Then ask your agent in a trusted checkout:

> Use adaptorch-verify on my current change. Run the relevant local tests once. Tell me what passed, what was skipped, and what evidence is still missing.

In Claude Code 2.1.275 or later (in VS Code 2.1.353 or later) you can install all five skills as a plugin instead:

```
/plugin install adaptorch-skills --marketplace dmae97/adaptorch-skills
```

For the full collection in another agent, run `npx skills@1.11.0 add dmae97/adaptorch-skills`. To inspect the list first, append `--list`. For a specific target, add `-a codex` or `-a cursor`. You can also copy the chosen folder from `skills/` into your agent's project skills directory and keep the [license](LICENSE) alongside it.

## Reproduce it

Try these commands in a new directory. The [shipping example](examples/test_shipping.py) needs only Git and Python 3.10+. Use `python3` if that's how Python is installed.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

Both commands exit successfully. The first reports `OK (skipped=1)` because the rate table is missing. The second runs the same test with a fixture and checks that standard shipping costs 500 cents.

**A useful answer from the agent**

> The first run skipped the only test. Once the rate table was supplied, the standard-rate check passed. Express shipping remains untested.

### Now make it wrong by one cent

The [second example](examples/one_cent.py) adds a one-cent error in memory for the duration of each command. Your checkout stays unchanged.

```sh
python -m examples.one_cent -v MissingRates
python -m examples.one_cent -v WithRates
```

| Same bug, different fixture | Exit | Evidence |
| --- | --- | --- |
| No rates available | 0 | `OK (skipped=1)` even with the bug |
| Rates loaded | 1 | `AssertionError: 501 != 500` |

The second failure is intentional. Ask your agent which run could catch the bug and why. [CI](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml) checks all four outcomes, the skill index and the documentation. This exercise measures the test runner's behavior. Agent responses can vary.

## Pick the right skill

| When you need to… | Skill | Expected output |
| --- | --- | --- |
| Decide where to start | [using-adaptorch](skills/using-adaptorch/SKILL.md) | The smallest check that answers the question |
| Confirm a fix | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | The revision, command, outcome, skips, rewritten tests and remaining gap |
| Split work across agents | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | Parallel tasks, shared files and integration order |
| Review a pull request | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | Changed files, test edits, sensitive paths and execution evidence |
| Compare two explanations | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | Source references, conflicting evidence and an unresolved question |

## How do I check a real run?

From a trusted clone of this repository, try the optional Python 3.10+ tools. They use only the standard library. The first two commands run a test. The second intentionally exits 2.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

| Question | What to inspect |
| --- | --- |
| Did this change hide a failing test or rewrite an expectation? | The [test gate](skills/adaptorch-verify/scripts/test_gate.py) comes with `adaptorch-verify`. It runs your command on the change, then again with the test files of the base, and compares the two runs test by test. |
| Can Claude Code be sent back when a test went missing? | Yes, with an optional [Stop hook](docs/stop-hook.md) that you add yourself. |
| Can a skipped test pass the check? | The [unittest adapter](docs/check-run.md) reports `all_skipped` for this example. It compares the Git revision and tracked state before and after the run. |
| Can I check pytest, vitest, jest, Go, or Cargo XML? | The [JUnit XML adapter](docs/junit-evidence.md) verifies suite headers safely and classifies observations against `--snapshot-only` Git snapshots. |
| Can I check a CI report offline? | The [JSON evaluator](docs/evidence.md) compares supplied snapshots, case IDs and counters. The caller is responsible for the source of those observations. |
| Can I review a local PR diff without API keys? | The [local PR guard](docs/pr-guard.md) checks diff scope, test touches, CI/sensitive paths, credential patterns, and optional `--evidence` freshness offline. |
| Can two agents edit the same directory? | The [planner](docs/plan.md) separates overlapping writes and reads, computes CPM slack, conflict-clique lower bounds, redundant edges, topology, and a non-barrier timeline. No tasks are launched. |
| Do two explanations have independent sources? | The [claim synthesizer](docs/synthesize.md) deduplicates shared model/derived provenance and flags competing hypotheses that lack a discriminating primary source. |
| How can my agent choose a skill? | Use the ID explicitly, or let the host select from the available names and descriptions. See the [selection exercise](docs/selection.md), [JSON catalog](catalog.json) and [plain-text navigation](llms.txt). |

## What runs where

- **Installation** copies skill instructions and UI metadata via the skills CLI. With `adaptorch-verify` comes one Python file, the [test gate](skills/adaptorch-verify/scripts/test_gate.py). The helpers in `tools/` require a separate clone. No hooks, CI workflows or remote connections are installed. The Claude Code plugin adds the same five skills. It copies the whole repository to your disk, but nothing in `tools/`, `checks/`, `tests/` or `examples/` starts on its own. The installer and your agent have their own network and data settings.
- **Local verification** uses your repository's test runner and your agent's existing permissions. Review commands before allowing them. Project tests can read files and use the network. A written summary carries no independent attestation.
- **Optional integrations** include a read-only [GitHub Action](https://github.com/dmae97/adaptorch-action) (v1.3.0) and a companion [MCP server and CLI](https://github.com/dmae97/Adaptorch-MCP) for an existing, authorized [AdaptOrch](https://adaptorch.com) connection. Remote work requires explicit approval of the destination, data and budget.

## For AI coding agents (Claude Code, Codex, Cursor, Copilot, OpenCode)

Install the skills collection once:

```sh
npx skills@1.11.0 add dmae97/adaptorch-skills
```

Route requests deterministically to the smallest matching skill and offline Python 3.10+ stdlib tool:

| Intent / trigger | Skill | Offline CLI | Exit codes |
| --- | --- | --- | --- |
| Unsure where to start | [using-adaptorch](skills/using-adaptorch/SKILL.md) | — | — |
| Verify a fix or catch skipped, hidden or rewritten tests | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | `python scripts/test_gate.py --base origin/main -- <test command>` in the installed skill, or `adaptorch-gate` | `0` pass, `1` fail, `2` hold or review, `3` could not start |
| Review a local PR or diff before merge | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | `python tools/pr_guard.py --repo . --base origin/main` | `0` OK, `1` blocked, `2` error |
| Split parallel tasks with shared files | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | `python tools/plan.py --input tasks.json` | `0` plan, `2` cycle/invalid |
| Compare competing explanations/sources | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | `python tools/synthesize.py --input claims.json` | `0` report, `2` cycle/invalid |

The tools print JSON on stdout with fixed reason codes. The test gate prints text in a terminal and JSON otherwise, and it shows the lines of a test that changed. The other tools never echo secrets, failure stack traces, or source paths by default. Machine-readable discovery: [catalog.json](catalog.json) · [llms.txt](llms.txt) · [adaptorch.com/llms.txt](https://adaptorch.com/llms.txt).

## What it does not replace

These checks tell you what ran and what a change did to its tests. They do not read the code for you: keep your linter, your reviewers and any review bot that you like. [Other tools](docs/test-gate.md#other-tools) names projects that check a fix or a test suite in another way.

## Frequently asked questions

**How do I stop a coding agent from claiming skipped tests passed?**
Install [adaptorch-verify](skills/adaptorch-verify/SKILL.md) and let the agent run its `scripts/test_gate.py`. It exits `2` when no test ran, when a test of the base no longer runs and no longer passes, or when a test passes only because the change rewrote it.

**Does AdaptOrch Skills send code or require an API key?**
No. The five Markdown skills, the test gate and the six stdlib Python tools run locally without an AdaptOrch account, API key, or network request.

**Where is the privacy policy, and where can I ask?**
The skills and the test gate collect nothing. The [privacy policy](https://adaptorch.com/privacy) covers the hosted AdaptOrch service, which is separate. For questions and problems, [open an issue](https://github.com/dmae97/adaptorch-skills/issues).

**Which test runners and coding agents are supported?**
The skills install with `npx skills@1.11.0 add dmae97/adaptorch-skills` for Claude Code, OpenAI Codex, Cursor, GitHub Copilot, and compatible agents. The test gate reads pytest, unittest, Vitest, Jest, `node --test`, Mocha, Bun, Deno and Go without setup, and the JUnit XML of any other runner.

**How do AdaptOrch Skills and AdaptOrch PR Guard GitHub Action work together?**
Use AdaptOrch Skills locally in your coding agent for task planning, test verification, claim auditing, and pre-push diff checks; add [dmae97/adaptorch-action](https://github.com/dmae97/adaptorch-action) in CI for automated PR diff sizing, module coupling waves, CI supply-chain hazard alerts, and SARIF 2.1.0 output.

## A runner we should test?

[Share a minimal example](CONTRIBUTING.md) where a command looked successful but the intended check never ran. A redacted summary and the runner version are enough.

[ClassicMate Installation and Use License](LICENSE) · Copyright (c) 2026 ClassicMate.

<a href="https://www.claudeai.directory/launches/adaptorch-skills" target="_blank" rel="noopener"><img src="https://www.claudeai.directory/badge/adaptorch-skills" alt="adaptorch-skills - Listed on Claude AI Directory" width="220" height="54"/></a>

