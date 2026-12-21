# Can an agent choose the right skill?

We gave three separate coding-agent sessions the same [30 requests](../checks/selection.json) in English and Korean. Each received one menu, no answer key, no repository context, and an instruction to pick one skill or decline. The prompts and intended labels were fixed before editing the descriptions. We wrote the prompts ourselves and saw them during development.

| Menu | Exact matches | False triggers on the 8 unrelated requests |
| --- | ---: | ---: |
| [Original names and descriptions](https://github.com/dmae97/adaptorch-skills/tree/15bc08f249ad1db818633e1867d2eaeec39f15e4/skills) | 27/30 | 0/8 |
| Updated names and descriptions | 30/30 | 0/8 |
| Names and directory paths alone | 30/30 | 0/8 |

The original session declined requests 5, 11 and 17 about comparing incident evidence. The revised description mentions conflicting explanations and Korean incident language. The names-only session matched all labels too. This small development exercise cannot isolate an effect from rewriting descriptions. It does not measure real tool invocation, model quality, indexing or production usage.

## Repeat with another selector

Export only the menu and requests with `python checks/selection.py` or add `--names-only`. Use a separate session without repository access. Ask it to treat every request independently and return a JSON array of integer choices in order. Never run the requests.

| ID | Choice |
| ---: | --- |
| 0 | none |
| 1 | using-adaptorch |
| 2 | adaptorch-verify |
| 3 | adaptorch-pr-guard |
| 4 | adaptorch-dag-plan |
| 5 | adaptorch-synthesize |

Save the returned array outside the checkout. Run `python checks/selection.py --score path/to/answers.json`. CI checks the scoring logic and fixture coverage. It makes no model calls.

## Recorded choices

Original menu

```json
[2,0,4,3,0,1,0,2,0,3,0,4,2,3,1,4,0,0,2,0,3,0,4,5,2,1,0,0,4,3]
```

Updated menu

```json
[2,0,4,3,5,1,0,2,0,3,5,4,2,3,1,4,5,0,2,0,3,0,4,5,2,1,0,0,4,3]
```

Names and paths

```json
[2,0,4,3,5,1,0,2,0,3,5,4,2,3,1,4,5,0,2,0,3,0,4,5,2,1,0,0,4,3]
```

The selector sees public metadata. Real hosts may expose a different subset. See the [Agent Skills description guide](https://agentskills.io/skill-creation/optimizing-descriptions) and [Codex skills documentation](https://developers.openai.com/codex/skills/).
