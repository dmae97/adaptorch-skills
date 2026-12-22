# AdaptOrch Skills

**Your agent says the tests passed. Which assertions actually ran?**

[한국어](README.ko.md) · [Try the example](#reproduce-it) · [Codex workflow](docs/codex.md) · [Skill catalog](catalog.json) · [Report a missed check](CONTRIBUTING.md)

![Two Python unittest commands exit 0. MissingRates skips the test. WithRates checks the 500-cent shipping rate.](docs/shipping.svg)

AdaptOrch Skills helps Codex, Cursor and Claude Code users check test evidence before accepting a fix. Start with [adaptorch-verify](skills/adaptorch-verify/SKILL.md). It asks the agent to match a claim to the current Git change, the command it ran and the behavior the test exercised. Local checks need no AdaptOrch account, API key or MCP server.

## Install one skill

Run this in your project with Node.js and npm available. Choose the target agent when prompted. The tested installer, `skills@1.11.0`, requires Node.js 22.20 or newer.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

Then ask your agent in a trusted checkout:

> Use adaptorch-verify on my current change. Run the relevant local tests once. Tell me what passed, what was skipped, and what evidence is still missing.

For the full collection, run `npx skills add dmae97/adaptorch-skills`. To inspect the list first, append `--list`. For a specific target, add `-a codex` or `-a cursor`. You can also copy the chosen folder from `skills/` into your agent's project skills directory and keep the [license](LICENSE) alongside it.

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
| Confirm a fix | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | The revision, command, outcome, skips and remaining gap |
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
| Can a skipped test pass the check? | The [unittest adapter](docs/check-run.md) reports `all_skipped` for this example. It compares the Git revision and tracked state before and after the run. |
| Can I check pytest, vitest, jest, Go, or Cargo XML? | The [JUnit XML adapter](docs/junit-evidence.md) verifies suite headers safely and classifies observations against `--snapshot-only` Git snapshots. |
| Can I check a CI report offline? | The [JSON evaluator](docs/evidence.md) compares supplied snapshots, case IDs and counters. The caller is responsible for the source of those observations. |
| Can I review a local PR diff without API keys? | The [local PR guard](docs/pr-guard.md) checks diff scope, test touches, CI/sensitive paths, credential patterns, and optional `--evidence` freshness offline. |
| Can two agents edit the same directory? | The [planner](docs/plan.md) separates overlapping writes and reads, computes CPM slack, conflict-clique lower bounds, redundant edges, topology, and a non-barrier timeline. No tasks are launched. |
| Do two explanations have independent sources? | The [claim synthesizer](docs/synthesize.md) deduplicates shared model/derived provenance and flags competing hypotheses that lack a discriminating primary source. |
| How can my agent choose a skill? | Use the ID explicitly, or let the host select from the available names and descriptions. See the [selection exercise](docs/selection.md), [JSON catalog](catalog.json) and [plain-text navigation](llms.txt). |

## What runs where

- **Installation** copies skill instructions and UI metadata via the skills CLI. The Python helpers require a separate clone. No hooks, CI workflows or remote connections are installed. The installer and your agent have their own network and data settings.
- **Local verification** uses your repository's test runner and your agent's existing permissions. Review commands before allowing them. Project tests can read files and use the network. A written summary carries no independent attestation.
- **Optional integrations** include a read-only [GitHub Action](https://github.com/dmae97/adaptorch-action) example and a comparison workflow for an existing, authorized [AdaptOrch](https://adaptorch.com/?utm_source=adaptorch-skills&utm_medium=readme&utm_campaign=skills) connection. Remote work requires explicit approval of the destination, data and budget.

## A runner we should test?

[Share a minimal example](CONTRIBUTING.md) where a command looked successful but the intended check never ran. A redacted summary and the runner version are enough.

[Installation and use license](LICENSE) · Personal and internal business use permitted. Please link to this repository instead of redistributing its files.
