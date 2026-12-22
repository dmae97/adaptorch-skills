# Check a change in Codex

Use this workflow for a patch that touches several files and needs a review before merging. The skills provide instructions. You decide which commands the agent can run and who can release the change.

## Install in a project

```sh
npx skills add dmae97/adaptorch-skills --skill "*" -a codex
```

Before it installs, the installer shows security scan results. On 22 December 2026 Snyk rated adaptorch-verify Medium, so the question `Proceed with installation anyway?` starts on No and pressing Enter cancels the install. Read the [Snyk finding](https://www.skills.sh/dmae97/adaptorch-skills/adaptorch-verify/security/snyk) and choose Yes only if you accept it.

Without `--skill` the installer shows a list to pick from. To install only the evidence check, use `--skill adaptorch-verify`. Reopen the agent session if necessary. The [Codex manifest](../.codex-plugin/plugin.json) declares the skills directory. Each skill also has a display name and starter prompt in `agents/openai.yaml`. Neither mechanism configures a remote server.

## Try one full change

1. Ask **$adaptorch-dag-plan** to plan a parser change, fixture update and integration check. Specify that the audit reads the whole source directory. The [sample plan](../examples/tasks.json) gives the parser and fixtures separate outputs. The audit waits for the parser write. If the audit depends on the new parser's behavior, explicitly declare that dependency.
2. After authorized changes, ask **$adaptorch-verify** to check the current revision. Give the test command or a specific case. Ask for the actual pass and skip counts. If the code changes while tests run, wait for a stable revision before treating a result as current.
3. Ask **$adaptorch-pr-guard** to compare the reviewed base and head, including changed tests, sensitive files and any unverified claims. A change to a test file alone cannot establish execution. Keep the review in the session until someone authorizes posting.

For unclear requests, **$using-adaptorch** selects a starting check. Use **$adaptorch-synthesize** only when you need to contrast evidence for competing explanations. Compare local sources first.

## Check the claim yourself

In a reviewed clone of this project, run `python tools/check_run.py examples.test_shipping.MissingRates`. The underlying test runner reports success with one skip. The helper returns an inconclusive result and exits 2. Try `WithRates` instead to exercise the assertion.

For a different repository, run the reviewed helper by absolute path from the target Git project. Read the [runner limitations](check-run.md) before using it. The skills work with an existing approved project test command when the helper is unavailable.

## Korean prompt

> $adaptorch-verify 지금 수정한 코드의 테스트를 확인해 줘. 마지막 편집 이후 실행된 검사만 구분하고, 건너뛴 검사가 있다면 어떤 주장이 아직 확인되지 않았는지 알려 줘.
