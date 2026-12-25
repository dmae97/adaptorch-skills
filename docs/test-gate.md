# The test gate

An exit code of 0 says that a process ended well. It does not say that a test ran, that the test is still the one you wrote, or that a new test shows anything. The [test gate](../skills/adaptorch-verify/scripts/test_gate.py) answers these questions for one change. It is one Python file without dependencies, and it runs on your machine.

![python -m unittest says OK. The gate says REVIEW and shows the old and the new line of the rewritten test.](test-gate.svg)

## Run it

You need Git, Python 3.10 or newer and [uv](https://docs.astral.sh/uv/). Try the made-up change from the picture first:

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --demo
```

Then leave out `--demo` in your own project. Without options the gate looks for the base and for the test command by itself and prints which ones it took.

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --base origin/main -- npm test
```

The commands name a release, so an update never arrives by surprise. Without uv, run the file itself: `python skills/adaptorch-verify/scripts/test_gate.py -- npm test`.

| Option | Meaning |
| --- | --- |
| `--base` | Where the change starts, such as `origin/main`. By default the last commit while files are changed, else the main branch |
| `--report` | Path or glob of a JUnit file that your command writes. An old file there is deleted before the run. Only for runners that are not in the list below, and for a command that already asks for a report of its own, such as `pytest --junitxml=out.xml` |
| `--timeout` | Seconds for each run of the command, 600 by default |
| `--no-proof` | Do not run the new and edited tests on the old code |
| `--format` | `text`, `json` or `markdown`. By default text in a terminal, else JSON |

**Runners that need no setup:** pytest, `python -m unittest`, Vitest, Jest, `node --test`, Mocha, `bun test`, `deno test` and `go test`, also behind `npm test`, `pnpm test` or `yarn test` when the script ends with the runner. The gate turns the watch mode of Vitest and Jest off, so `vitest`, `jest --watch` and `react-scripts test` end after one run. We checked Vitest 1, 2, 3 and 5, Jest 27, 29 and 30, react-scripts 5, Mocha 10 and 12, Node.js 18, 20, 22 and 24, Bun 1.5, Deno 2.9, Go 1.27 and pytest 9.2.

## What it says

| Verdict | Exit | Meaning |
| --- | ---: | --- |
| `PASS` | 0 | Tests ran, and every test of the base that passed on the base still passes |
| `REVIEW` | 2 | Tests of the base fail on the new code and pass only as this change rewrote them. Or the comparison was not possible |
| `HOLD` | 2 | No test ran. Or a test of the base no longer passes and this change no longer runs it. Or files changed while the tests ran |
| `FAIL` | 1 | The command failed, or its report shows a failed test |
| none | 3 | The gate could not start |

For each test in question it shows the file, the line, and the old next to the new source. When the test itself is the same, it shows what changed around it, such as a helper or a `beforeEach`. When the tests of the base cannot even start on the new code, for example because the change drops a package that they import, it says `REVIEW` and shows their last error.

It also counts the new and edited tests that fail on the old code. A bug fix should have at least one. This count never changes the verdict, because a test that describes old behavior is fine too.

## How it works

1. It runs your command on the change and reads the outcome of every test.
2. It writes two copies, the base and the change. In the copy of the change it puts back every file of the base that decides what a test means. Then it runs the same command there. This run is left out when no such file changed.
3. If a test fails or is skipped there, it asks the base about that test, and looks a second time before it holds anything against the change.
4. If the change adds or edits tests, it runs them on the old code.

**Which files decide what a test means.** Everything in a folder called `test`, `tests`, `__tests__`, `spec`, `specs`, `testdata`, `__snapshots__`, `__mocks__` or `__fixtures__`, in a folder such as `Shop.Tests`, the usual file names of the runners above, stored snapshots, and the settings of the runners, such as `pytest.ini`, `vitest.config.ts`, the `Makefile` and the scripts in `package.json`. The gate also takes what your pytest settings name in `python_files`, the files that the test report names, and data files that a test names and no code does. A file that your code imports counts as code.

Your working tree and the Git index stay as they are, and the copies are deleted at the end. The tests run with your permissions, not in a sandbox. Tokens of GitHub Actions are removed from their environment.

The runs on the old code get at most three times the time of the first run (at least 60 seconds), and on Linux four times its memory (at least 2 GB). A new test can hang there or eat all memory, because that is what the change repaired. The answer is then `unknown`.

## Before each push

Add this to `.pre-commit-config.yaml` and run `pre-commit install --hook-type pre-push`:

```yaml
repos:
  - repo: https://github.com/dmae97/adaptorch-skills
    rev: v1.3.0
    hooks:
      - id: adaptorch-gate
        # args: [--, npm, test]   # when the gate does not find your test command
```

It judges the branch that is checked out, from the last commit that the remote has. So check out the branch that you push. `git push --no-verify` skips it.

## In CI

On GitHub, use the [Action](https://github.com/dmae97/adaptorch-action). It adds the verdict to the job summary, marks the lines in the pull request and can wait for a reviewer's label. Elsewhere, run the command from above after a full checkout and use its exit code.

## What we measured

Measured on 2026-12-25. We ran the gate on the last 20 code changes of 14 open source projects in Python, JavaScript and Go. None of them was used to make the rules for the verdicts. Of these 280 changes, 258 pass their own tests on our machine and could be judged.

- 18 of 258 got `REVIEW` or `HOLD`: 7%, with a 95% interval of 4% to 11%, and of 3% to 12% when whole projects are resampled. Each one was compared with its diff. Every time the change had altered, skipped or dropped a test of the base that fails on the new code. So this is how often a person has to look, not a count of bugs.
- The command ran 2.8 times per change on average, the first run included.
- 143 changes added or edited tests. In 122 of them at least one of these tests fails without the change.
- In 18 changes that we wrote to hide a failing test, the Action with `test-gate: enforce` stopped 15. Its version 1.2.2, which has no test gate, stopped 1. All 6 honest ones passed. Our own cases do not tell how often this happens in real projects.

Rates differ between projects. Earlier versions of the gate flagged 34 of 280 changes in another 14 projects (12%, interval 9% to 17%), and 12 of 49 in an app that takes AI-written pull requests (24%, 15% to 38%).

## What it misses

- Code that recognizes the input of a test and answers with the expected value.
- Product code that patches the assertions or the report from inside the test process, or that removes tests from the run.
- A command that runs only a part of the suite. The gate judges what the command runs.
- Tests inside a code file, such as a doctest or a Rust `mod tests`, cannot run without the code around them. When an old one changes, the gate says `REVIEW` and shows it, but it cannot say whether it would still pass.
- A pass covers only the tests that ran. It does not prove that the change is correct.

A test that gets a new name while the change also alters what it tests can read as "no longer run". Check the lines that the gate shows.

## Other tools

Running a test without the fix to see whether it fails is an old idea. [Bite](https://pypi.org/project/bite-check/) is built around it: it takes a fix out of the code and runs the tests again. A mutation tester such as mutmut or Stryker breaks the code in many small ways to grade a whole suite. The gate starts from the other side: it asks whether the change left the tests of the base alone.
