# AdaptOrch Skills

Five skills that make a coding agent show what it checked. They are plain text: no script, no hook, no server, no account and no API key.

Try: "Check my current diff and tell me which tests actually ran."

| Skill | What you get |
| --- | --- |
| `adaptorch-verify` | Which tests ran, which were skipped, and whether the change rewrote or hid a test |
| `adaptorch-pr-guard` | Four facts about a pull request before you merge it |
| `adaptorch-dag-plan` | An order for tasks that several agents share, with one owner for each file |
| `adaptorch-synthesize` | Competing claims next to their sources, and what is still open |
| `using-adaptorch` | Help with choosing one of the four |

## What the skills do on your machine

The agent reads your repository with Git and runs your own test command after you agree. `adaptorch-verify` may add a temporary Git worktree next to your project and removes it at the end. The skills send nothing anywhere. If you have connected an AdaptOrch server yourself, `adaptorch-synthesize` asks before it uses it.

They do not prove that a change is correct, and they never approve or merge one.

## The other edition

[github.com/dmae97/adaptorch-skills](https://github.com/dmae97/adaptorch-skills) has the same skills with a Python script that compares the tests by itself and a pre-commit hook. This branch holds the text alone, for plugin directories that take no script files.

```text
/plugin install adaptorch-skills --marketplace dmae97/adaptorch-skills
```

Questions and problems: [issues](https://github.com/dmae97/adaptorch-skills/issues). MIT license.
