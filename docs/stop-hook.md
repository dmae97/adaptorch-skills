# Check the tests each time Claude Code wants to stop

A Stop hook runs a command when Claude Code is about to end its turn. This one runs the bundled [test gate](../skills/adaptorch-verify/scripts/test_gate.py). When the gate does not say `PASS`, Claude gets the reason and keeps working. Nothing installs this hook for you.

## Set it up

1. Install the skill in the project: `npx skills@1.11.0 add dmae97/adaptorch-skills --skill adaptorch-verify -a claude-code`.
2. Add this block to `.claude/settings.json`. Name your own base branch, and put your own test command behind the last `--`. pytest, unittest, Vitest, Jest, `node --test`, Mocha, Bun, Deno and Go need no report option, also behind `npm test`.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PROJECT_DIR}\"/.claude/skills/adaptorch-verify/scripts/test_gate.py --hook --base origin/main -- python -m pytest -q",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
```

3. Try it. Change the expected value in a test that passes and the code with it, then ask Claude a question. The hook should answer `Test gate: REVIEW` and show the old and the new line of the test.

## What it does

| Situation | Result |
| --- | --- |
| Nothing differs from the base | The tests do not run. Claude stops. |
| `PASS` | Claude stops. |
| `FAIL`, `HOLD` or `REVIEW` | Exit 2. Claude reads the reason and continues. |
| The gate cannot start | Exit 2. Claude reads that nothing was checked. |
| Claude is already continuing because of this hook | Claude stops. One reminder keeps it out of a loop, so read the last message before you trust the work. |

Name a base that the agent does not move, such as `origin/main`. Without `--base` the gate compares with the last commit, and an agent that commits before it stops would pass unseen.

The gate runs your command once when no test, snapshot or test setting changed and no test is skipped under a condition such as `skipif`. Otherwise it runs it up to five times, and a sixth time when some tests need a file that Git ignores. Use a command that ends within a minute, keep `timeout` above six times that, or keep the check in CI with the [GitHub Action](https://github.com/dmae97/adaptorch-action). A hook runs with your permissions, so review the script and the command before you add them. An agent that can edit `.claude/settings.json` can also remove the hook.

The fields and exit codes follow the [Claude Code hooks reference](https://code.claude.com/docs/en/hooks), read on 2026-12-24.
