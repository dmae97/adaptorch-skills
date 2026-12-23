# AdaptOrch Skills

**Your agent says the tests passed. Which assertions actually ran?**

We gave [eight test runners](#eight-test-runners-exit-0-on-a-skipped-test) a failing test that was marked as skipped. pytest, Jest, Vitest, Go, Cargo and the others all exited 0.

[한국어](README.ko.md) · [Try the example](#try-the-example) · [All five skills](#pick-the-right-skill) · [Codex workflow](docs/codex.md) · [Report a missed check](CONTRIBUTING.md)

![The same Python test run twice, with exit code 0 both times. Without the rate table it was skipped and its assertion never ran. With the rate table it checked the 500-cent shipping rate.](docs/shipping.svg)

## Install one skill

[adaptorch-verify](skills/adaptorch-verify/SKILL.md) tells your agent what to report before it says "tests passed": the revision it checked, the command it ran, which tests were skipped and what is still unchecked.

Run this in your project. You need Node.js 22.20 or newer.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

Choose your agent when prompted, or add `-a codex`, `-a claude-code` or `-a cursor` (Grok Build, formerly Cursor). If Grok Build in the terminal does not list the skill, install it with `-a grok -g`, which puts it in `~/.agents/skills/` in your home folder.

The installer also shows security scan results. On 22 December 2026 Snyk rated this skill Medium, because it reads Git changes and test output that other people may have written. The skill tells your agent to treat that text as data, but an agent can still be misled. With that rating the question `Proceed with installation anyway?` starts on No, and pressing Enter cancels the install. Read the [Snyk finding](https://www.skills.sh/dmae97/adaptorch-skills/adaptorch-verify/security/snyk) and choose Yes only if you accept it.

Then ask in a repository you trust, because its tests run with your agent's permissions:

> Use adaptorch-verify on my current change. Run the relevant local tests once. Tell me what passed, what was skipped, and what evidence is still missing.

In Claude Code you can also type `/adaptorch-verify`, in Codex `$adaptorch-verify`. Expect an answer shaped like this one. It is the example from the skill file, not a recorded session.

| Field | Example |
| --- | --- |
| Claim | Standard shipping costs 500 cents |
| Observation | One test selected, one skipped because the rate table was missing, exit 0 |
| Verdict | Unverified. No shipping assertion ran. |
| Next check | Load the approved fixture and rerun the affected case. |

An Agent Skill is a short instruction file that your agent reads when a task matches it. This repository has five, for Codex, Claude Code and Grok Build (formerly Cursor). They are free, and you need no AdaptOrch account, API key or MCP server.

## Try the example

You need Git and Python 3.10 or newer. Use `python3` if that is how Python is installed.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

Both commands exit 0. The first reports `OK (skipped=1)` because the rate table is missing. The second runs the same test with rates and checks that standard shipping costs 500 cents. Neither one tests express shipping.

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

The second command is meant to fail. Ask your agent which run could catch the bug and why. [CI](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml) checks all four outcomes. This measures the test runner. Agent answers can vary.

## Eight test runners exit 0 on a skipped test

We gave each of eight runners one test with a failing assertion, marked as skipped.

| Runner | What it prints | Exit |
| --- | --- | ---: |
| unittest (Python 3.13.18) | `OK (skipped=1)` | 0 |
| pytest 9.1.1 | `1 skipped` | 0 |
| Jest 30.5.2 | `Tests: 1 skipped, 1 total` | 0 |
| Vitest 5.1.2 | `Tests 1 skipped (1)` | 0 |
| Mocha 12.0.3 | `0 passing`, `1 pending` | 0 |
| `node --test` (Node.js 22.24.0) | `pass 0`, `skipped 1` | 0 |
| `go test` (Go 1.27.5) | `ok` | 0 |
| `cargo test` (Cargo 1.97.0) | `test result: ok. 0 passed; 0 failed; 1 ignored` | 0 |

This is normal behavior. Exit code 0 means that nothing failed. It does not mean that anything was checked. We ran all eight with default settings on Linux on 22 December 2026 and wrote down [the test files, the commands and how to make each runner show a skip](docs/skipped-runs.md).

## Pick the right skill

| When you need to… | Skill | What you get back |
| --- | --- | --- |
| Confirm a fix | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | Revision, command, outcome, skips and what is still unchecked |
| Review a pull request | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | Changed files, test edits, sensitive paths and any evidence that tests ran |
| Split work across agents | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | Parallel tasks, shared files and integration order |
| Compare two explanations | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | Sources, conflicting evidence and the open question |
| Decide where to start | [using-adaptorch](skills/using-adaptorch/SKILL.md) | The smallest check that answers your question |

Install all five with `npx skills add dmae97/adaptorch-skills --skill "*"`. In Claude Code you can install them as a plugin instead:

```text
/plugin marketplace add dmae97/adaptorch-skills
/plugin install adaptorch-skills@adaptorch-skills
```

## When to use something else

- **You want a check on every pull request, with no agent involved.** Use our [AdaptOrch PR Guard](https://github.com/dmae97/adaptorch-action) GitHub Action. It warns when source changes and no test file does, or when test files shrink next to added or edited source lines.
- **Your agent claims success without running anything.** Use `verification-before-completion` from [superpowers](https://github.com/obra/superpowers). It makes the agent run the check first. adaptorch-verify looks at what that check really covered. You can use both.
- **You want new tests.** These skills check evidence. They do not write tests.
- **You want proof that the code is correct.** A passing assertion covers one case. No skill can turn that into a guarantee.
- **You want a sandbox.** Your tests run with your agent's permissions.

We also run AdaptOrch, a hosted service with paid plans. The skills do not need it.

## Optional local tools

The skills are plain Markdown and work without these. For a machine-readable verdict, clone this repository and run the Python 3.10+ tools. They use only the standard library.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

The first command returns `pass`. The second returns `inconclusive` with the reason `all_skipped` and exits 2. The third prints a schedule with `parser` and `fixtures` first, then `audit` and `integration`.

| Question | Tool |
| --- | --- |
| Did the selected unittest cases run, and did the code stay the same meanwhile? | [`check_run.py`](docs/check-run.md) |
| How many tests passed or were skipped in this JUnit XML from pytest, Vitest, Jest, Go or Cargo? | [`junit_evidence.py`](docs/junit-evidence.md) |
| Does an earlier or CI result still match this revision? | [`evidence.py`](docs/evidence.md) |
| Does my local diff touch tests, workflows or credential patterns? | [`pr_guard.py`](docs/pr-guard.md) |
| Which tasks can agents work on at the same time? | [`plan.py`](docs/plan.md) |
| Do two explanations rest on independent sources? | [`synthesize.py`](docs/synthesize.md) |

In one session an agent saw only the skill names and descriptions and answered all [30 example requests](docs/selection.md) correctly. Eight of them fit no skill, and it picked none for those. We wrote the requests ourselves. Agents can also read the [JSON catalog](catalog.json) or [`llms.txt`](llms.txt).

## What runs where

- **Installing** adds two text files per skill and a `skills-lock.json` to your project. With the installer's defaults the files go to `.agents/skills/`, which Codex and the Agents Window of Grok Build read, and Claude Code gets a link in `.claude/skills/`. With `-a claude-code` the files go to `.claude/skills/` instead. With `-g` they go to your home folder, where every project can use them, and your project gets no new file. No hooks, workflows or remote connections are added.
- **The installer** is `skills`, a separate tool from Vercel. It sends anonymous usage data and asks skills.sh for the scan results unless you set `DISABLE_TELEMETRY=1`. It may offer its own `find-skills` skill at the end, and it keeps your last choices in `~/.agents/.skill-lock.json`.
- **The Claude Code plugin** copies this whole repository into Claude Code's plugin folder.
- **Removing** is `npx skills remove adaptorch-verify`. Add `-g` if you installed with `-g`. For the plugin, use `/plugin uninstall adaptorch-skills@adaptorch-skills`.
- **Checking** uses your repository's test runner with your agent's existing permissions. Project tests can read files and use the network. A summary written by an agent is not independent proof.
- **Remote work is optional.** Only `adaptorch-synthesize` can use an [AdaptOrch](https://adaptorch.com/?utm_source=adaptorch-skills&utm_medium=readme&utm_campaign=skills) connection you already have, after you approve the destination, data and budget. `adaptorch-pr-guard` may offer once to add the read-only GitHub Action.

## Seen a green run that checked nothing?

[Send a minimal example](CONTRIBUTING.md). The runner version and a redacted summary are enough. Leave out customer code, credentials, raw logs and internal paths.

## License

Free to install and use, unmodified, for personal and internal business work. This is not an open source license: it does not allow you to modify or publish the files. In a public repository, install with `-g` or keep the installed folders out of Git, and link here instead. See [LICENSE](LICENSE).
