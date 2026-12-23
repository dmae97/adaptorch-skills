# AdaptOrch Skills

**에이전트는 테스트가 통과했다고 합니다. 실제로 실행된 검사는 무엇이었을까요?**

반드시 실패하는 테스트를 건너뛰도록 표시하고 [테스트 러너 8개](#테스트-러너-8개는-건너뛴-테스트에도-종료-코드-0을-냅니다)로 실행해 봤습니다. pytest, Jest, Vitest, Go, Cargo를 포함해 전부 종료 코드 0으로 끝났습니다.

[English](README.md) · [예제 실행하기](#직접-실행해-보기) · [스킬 5개](#상황에-맞는-스킬) · [Codex 사용 예](docs/codex.md) · [사례 제보](CONTRIBUTING.md)

![같은 Python 테스트를 두 번 실행했고 종료 코드는 모두 0입니다. 요금표가 없을 때는 테스트를 건너뛰어 검사가 실행되지 않았습니다. 요금표가 있을 때는 배송비 500센트를 확인했습니다.](docs/shipping.svg)

## 스킬 하나로 시작하기

[adaptorch-verify](skills/adaptorch-verify/SKILL.md)는 에이전트가 "테스트 통과"라고 말하기 전에 무엇을 밝혀야 하는지 알려 주는 스킬입니다. 확인한 커밋, 실행한 명령, 건너뛴 테스트, 아직 확인하지 않은 부분을 함께 보고하게 합니다.

프로젝트 폴더에서 실행하세요. Node.js 22.20 이상이 필요합니다.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

에이전트를 고르라는 화면이 나오면 스킬을 쓸 에이전트를 고르세요. 명령 끝에 `-a codex`, `-a claude-code`, `-a cursor`(Grok Build, 옛 Cursor) 중 하나를 붙여 미리 지정해도 됩니다. 터미널에서 쓰는 Grok Build의 목록에 스킬이 나오지 않으면 `-a grok -g`를 붙여 설치하세요. 그러면 홈 폴더의 `~/.agents/skills/`에 들어갑니다.

설치 중에 보안 검사 결과도 나옵니다. 2026년 12월 22일에는 Snyk가 이 스킬을 Medium으로 표시했습니다. 스킬이 읽는 Git 변경 내용과 테스트 출력에 다른 사람이 쓴 글이 섞일 수 있기 때문입니다. 스킬은 그런 글을 지시가 아니라 자료로만 다루라고 에이전트에게 알리지만, 그래도 에이전트가 속을 수는 있습니다. 이 등급에서는 `Proceed with installation anyway?` 질문의 기본값이 No라서 그대로 Enter를 누르면 설치가 취소됩니다. [Snyk 결과](https://www.skills.sh/dmae97/adaptorch-skills/adaptorch-verify/security/snyk)를 읽어 보고 받아들일 수 있을 때만 Yes를 고르세요.

테스트는 에이전트의 권한으로 실행되니 신뢰하는 저장소에서 이렇게 요청하세요.

> adaptorch-verify로 지금 변경한 부분을 확인해 줘. 관련 로컬 테스트를 한 번만 실행하고, 통과한 항목과 건너뛴 항목, 근거가 부족한 부분을 나눠서 알려 줘.

Claude Code에서는 `/adaptorch-verify`, Codex에서는 `$adaptorch-verify`로 바로 부를 수도 있습니다. 답변은 이런 모양입니다. 실제 대화 기록이 아니라 스킬 파일에 있는 예시입니다.

| 항목 | 예시 |
| --- | --- |
| 주장 | 일반 배송비는 500센트입니다 |
| 관찰 | 테스트 1개를 골랐고, 요금표가 없어 1개를 건너뜀, 종료 코드 0 |
| 판정 | 확인되지 않음. 배송비 검사는 실행되지 않았습니다. |
| 다음 확인 | 승인된 테스트 데이터를 넣고 해당 경우를 다시 실행합니다. |

Agent Skill은 에이전트가 관련 있는 작업을 맡았을 때 읽는 짧은 지침 파일입니다. 이 저장소에는 Codex, Claude Code, Grok Build(옛 Cursor)에서 쓰는 스킬 5개가 있습니다. 무료이고 AdaptOrch 계정, API 키, MCP 서버는 필요 없습니다.

## 직접 실행해 보기

Git과 Python 3.10 이상이 필요합니다. Python을 `python3`로 실행하는 환경이라면 아래 명령의 `python`을 `python3`로 바꾸세요.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

두 명령 모두 종료 코드 0으로 끝납니다. 첫 번째는 요금표가 없어서 `OK (skipped=1)`을 출력합니다. 두 번째는 요금표를 넣고 같은 테스트를 실행해 일반 배송비가 500센트인지 확인합니다. 특급 배송비는 둘 다 확인하지 않습니다.

### 배송비를 1센트 틀리게 바꾸면

[두 번째 예제](examples/one_cent.py)는 명령을 실행하는 동안 메모리에만 1센트 오류를 넣습니다. 저장소 파일은 바뀌지 않습니다.

```sh
python -m examples.one_cent -v MissingRates
python -m examples.one_cent -v WithRates
```

| 같은 오류, 다른 조건 | 종료 코드 | 근거 |
| --- | --- | --- |
| 요금표 없음 | 0 | 오류가 있는데도 `OK (skipped=1)` |
| 요금표 있음 | 1 | `AssertionError: 501 != 500` |

두 번째 명령의 실패는 의도한 결과입니다. 어떤 실행이 오류를 잡을 수 있었는지, 그 이유가 무엇인지 에이전트에게 물어보세요. [CI](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml)가 네 가지 결과를 모두 확인합니다. 이 예제는 테스트 러너의 동작을 보여 줍니다. 에이전트의 답변은 달라질 수 있습니다.

## 테스트 러너 8개는 건너뛴 테스트에도 종료 코드 0을 냅니다

러너마다 반드시 실패하는 테스트를 하나씩 만들고, 건너뛰도록(skip) 표시한 뒤 실행했습니다.

| 러너 | 출력 | 종료 코드 |
| --- | --- | ---: |
| unittest (Python 3.13.18) | `OK (skipped=1)` | 0 |
| pytest 9.1.1 | `1 skipped` | 0 |
| Jest 30.5.2 | `Tests: 1 skipped, 1 total` | 0 |
| Vitest 5.1.2 | `Tests 1 skipped (1)` | 0 |
| Mocha 12.0.3 | `0 passing`, `1 pending` | 0 |
| `node --test` (Node.js 22.24.0) | `pass 0`, `skipped 1` | 0 |
| `go test` (Go 1.27.5) | `ok` | 0 |
| `cargo test` (Cargo 1.97.0) | `test result: ok. 0 passed; 0 failed; 1 ignored` | 0 |

모두 정상 동작입니다. 종료 코드 0은 실패한 테스트가 없다는 뜻일 뿐, 무언가를 확인했다는 뜻은 아닙니다. 2026년 12월 22일 Linux에서 기본 설정으로 실행했고, [테스트 파일과 명령, 러너별로 건너뛴 테스트를 드러내는 방법](docs/skipped-runs.md)을 정리해 두었습니다.

## 상황에 맞는 스킬

| 이럴 때 | 스킬 | 받는 결과 |
| --- | --- | --- |
| 수정이 맞는지 확인할 때 | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | 커밋, 명령, 결과, 건너뛴 테스트, 아직 확인하지 않은 부분 |
| PR을 검토할 때 | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | 바뀐 파일, 테스트 수정, 민감한 경로, 테스트를 실행했다는 근거가 있는지 |
| 여러 에이전트에게 작업을 나눠 맡길 때 | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | 병렬 작업, 겹치는 파일, 통합 순서 |
| 서로 다른 두 설명을 비교할 때 | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | 출처, 엇갈리는 근거, 남은 질문 |
| 무엇부터 할지 모를 때 | [using-adaptorch](skills/using-adaptorch/SKILL.md) | 질문에 답할 수 있는 최소한의 검사 |

5개를 모두 설치하려면 `npx skills add dmae97/adaptorch-skills --skill "*"`를 실행하세요. Claude Code에서는 플러그인으로 설치할 수도 있습니다.

```text
/plugin marketplace add dmae97/adaptorch-skills
/plugin install adaptorch-skills@adaptorch-skills
```

## 다른 도구가 맞는 경우

- **에이전트 없이 모든 PR을 자동으로 점검하고 싶다면** 저희가 만든 GitHub Action [AdaptOrch PR Guard](https://github.com/dmae97/adaptorch-action)를 쓰세요. 소스가 바뀌었는데 바뀐 테스트 파일이 없거나, 소스에 줄을 추가하거나 고치면서 테스트 코드가 줄어들면 경고합니다.
- **에이전트가 아무것도 실행하지 않고 성공했다고 말한다면** [superpowers](https://github.com/obra/superpowers)의 `verification-before-completion`을 쓰세요. 에이전트가 검사를 먼저 실행하게 합니다. adaptorch-verify는 그 검사가 실제로 무엇을 다뤘는지 살펴봅니다. 둘 다 써도 됩니다.
- **새 테스트가 필요하다면** 다른 도구를 쓰세요. 여기 있는 스킬은 근거를 확인할 뿐 테스트를 작성하지는 않습니다.
- **코드가 옳다는 증명이 필요하다면** 어떤 스킬로도 그런 증명은 얻을 수 없습니다. 검사 하나가 통과했다는 것은 그 검사가 다룬 경우 하나를 확인했다는 뜻일 뿐입니다.
- **격리된 실행 환경이 필요하다면** 따로 마련해야 합니다. 테스트는 에이전트의 권한으로 실행됩니다.

저희는 유료 요금제가 있는 호스팅 서비스 AdaptOrch도 운영합니다. 스킬을 쓰는 데는 필요하지 않습니다.

## 로컬 도구(선택 사항)

스킬은 Markdown 문서라서 아래 도구 없이도 동작합니다. 판정 결과를 JSON으로 받고 싶다면 저장소를 복제한 뒤 Python 3.10 이상에서 아래 도구를 실행하세요. 표준 라이브러리만 사용합니다.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

첫 명령은 `pass`를 반환합니다. 두 번째는 `all_skipped`를 이유로 `inconclusive`를 반환하고 종료 코드 2로 끝납니다. 세 번째는 `parser`와 `fixtures`를 먼저, `audit`와 `integration`을 그다음에 배치한 일정을 출력합니다.

| 궁금한 점 | 도구 |
| --- | --- |
| 고른 unittest가 실제로 실행됐고 그동안 코드가 그대로였나요? | [`check_run.py`](docs/check-run.md) |
| pytest, Vitest, Jest, Go, Cargo의 JUnit XML에서 통과한 테스트와 건너뛴 테스트는 각각 몇 개인가요? | [`junit_evidence.py`](docs/junit-evidence.md) |
| 이전 실행이나 CI 결과가 지금 커밋에도 유효한가요? | [`evidence.py`](docs/evidence.md) |
| 로컬 변경에 테스트나 워크플로 수정, 자격 증명처럼 보이는 문자열이 있나요? | [`pr_guard.py`](docs/pr-guard.md) |
| 어떤 작업을 여러 에이전트가 동시에 진행해도 되나요? | [`plan.py`](docs/plan.md) |
| 두 설명의 근거가 서로 독립적인가요? | [`synthesize.py`](docs/synthesize.md) |

에이전트가 이름과 설명만 보고 알맞은 스킬을 고르는지 [예시 요청 30개](docs/selection.md)로 시험했고, 한 세션에서 30개를 모두 맞혔습니다. 그중 8개는 맞는 스킬이 없는 요청이었고, 에이전트도 아무 스킬을 고르지 않았습니다. 요청은 저희가 직접 작성했습니다. 에이전트는 [JSON 목록](catalog.json)이나 [`llms.txt`](llms.txt)도 읽을 수 있습니다.

## 무엇이 어디에서 실행되나요

- **설치**하면 스킬마다 텍스트 파일 2개와 목록 파일 `skills-lock.json`이 프로젝트에 생깁니다. 기본값으로 설치하면 파일은 Codex와 Grok Build의 Agents Window가 읽는 `.agents/skills/`에 들어가고, `.claude/skills/`에는 Claude Code용 링크가 생깁니다. `-a claude-code`를 붙이면 파일이 `.claude/skills/`에 들어갑니다. `-g`를 붙이면 파일이 홈 폴더에 들어가서 모든 프로젝트에서 쓸 수 있고, 프로젝트에는 새 파일이 생기지 않습니다. 훅, 워크플로, 원격 연결은 추가되지 않습니다.
- **설치 도구** `skills`는 Vercel이 만든 별도 도구입니다. `DISABLE_TELEMETRY=1`을 설정하지 않으면 익명 사용 정보를 보내고 skills.sh에서 보안 검사 결과를 받아 옵니다. 마지막에 자체 스킬 `find-skills`를 권할 수 있고, 마지막으로 고른 설정을 `~/.agents/.skill-lock.json`에 저장합니다.
- **Claude Code 플러그인**으로 설치하면 이 저장소 전체가 Claude Code의 플러그인 폴더에 복사됩니다.
- **제거**하려면 `npx skills remove adaptorch-verify`를 실행하세요. `-g`로 설치했다면 끝에 `-g`를 붙이세요. 플러그인이라면 `/plugin uninstall adaptorch-skills@adaptorch-skills`를 실행하세요.
- **검사**할 때는 에이전트가 이미 가진 권한으로 저장소의 테스트 러너를 실행합니다. 테스트는 파일을 읽고 네트워크에 접근할 수 있습니다. 에이전트가 쓴 요약은 독립적인 증거가 아닙니다.
- **원격 작업**은 선택 사항입니다. 이미 연결해 둔 [AdaptOrch](https://adaptorch.com/?utm_source=adaptorch-skills&utm_medium=readme&utm_campaign=skills)를 쓸 수 있는 스킬은 `adaptorch-synthesize`뿐입니다. 이때도 전송 대상과 보낼 자료, 비용 한도를 사용자가 먼저 승인해야 합니다. `adaptorch-pr-guard`는 읽기 전용 GitHub Action을 추가할지 한 번 물어볼 수 있습니다.

## 검사한 것이 없는데 초록불이 떴다면

[작은 재현 예제](CONTRIBUTING.md)를 보내 주세요. 러너 버전을 적고 민감한 내용을 지운 요약이면 충분합니다. 고객 코드, 자격 증명, 로그 원문, 내부 경로는 올리지 말아 주세요.

## 라이선스

개인 용도나 조직 내부 업무에 수정 없이 무료로 설치해 쓸 수 있습니다. 오픈소스 라이선스는 아니며, 파일을 수정하거나 공개하는 것은 허용되지 않습니다. 공개 저장소에서는 `-g`로 설치하거나 설치된 폴더를 Git에서 제외하고, 파일 대신 이 저장소 링크를 공유해 주세요. 자세한 조건은 [LICENSE](LICENSE)에 있습니다.
