# AdaptOrch Skills

**에이전트가 테스트를 통과했다고 합니다. 실제로 실행된 검사는 무엇이었을까요?**

[English](README.md) · [예제 실행하기](#직접-재현하기) · [내가 쓰는 테스트 러너](#unittest만의-문제가-아닙니다) · [Codex 사용 예](docs/codex.md) · [사례 제보](CONTRIBUTING.md)

![두 Python 명령 모두 종료 코드가 0이다. 왼쪽은 테스트를 건너뛰었고 오른쪽은 배송비 500센트를 확인했다.](docs/shipping.svg)

AdaptOrch Skills는 Codex, Cursor, Claude Code에서 쓰는 Agent Skill 5개입니다. [adaptorch-verify](skills/adaptorch-verify/SKILL.md)부터 써 보세요. 에이전트가 "테스트 통과"라고 말할 때 현재 Git 변경, 실행한 명령, 건너뛴 테스트, 아직 확인하지 않은 부분을 함께 밝히도록 요청하는 스킬입니다. AdaptOrch 계정, API 키, MCP 서버는 필요 없습니다.

## 스킬 하나로 시작하기

프로젝트 폴더에서 실행합니다. Node.js 22.20 이상이 필요합니다.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

설치할 에이전트를 고르거나 `-a codex`, `-a cursor`, `-a claude-code`를 붙입니다. 신뢰하는 프로젝트에서 이렇게 요청하세요.

> adaptorch-verify로 지금 변경한 부분을 확인해 줘. 관련 테스트를 한 번 실행하고, 통과한 항목과 건너뛴 항목, 근거가 부족한 부분을 나눠서 알려 줘.

먼저 목록만 보려면 `npx skills add dmae97/adaptorch-skills --list`를 실행합니다. 이 스킬은 `skills@1.11.0`과 `skills@1.12.2`로 설치해 확인했습니다.

## 직접 재현하기

Git과 Python 3.10 이상이 필요합니다. Python 실행 파일이 `python3`라면 명령도 그에 맞춰 바꿉니다.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

두 명령 모두 종료 코드 0으로 끝납니다. 첫 번째는 요금표가 없어서 `OK (skipped=1)`을 출력합니다. 두 번째는 같은 테스트를 요금표와 함께 실행해 일반 배송비가 500센트인지 확인합니다.

**쓸모 있는 에이전트 답변의 예**

> 첫 실행은 하나뿐인 테스트를 건너뛰었습니다. 요금표를 넣은 뒤에는 일반 배송비 검사가 통과했습니다. 특급 배송비는 아직 확인하지 않았습니다.

### 배송비를 1센트 틀리게 바꾸면

[두 번째 예제](examples/one_cent.py)는 명령이 실행되는 동안 메모리에서만 1센트 오류를 넣습니다. 저장소 파일은 바뀌지 않습니다.

```sh
python -m examples.one_cent -v MissingRates
python -m examples.one_cent -v WithRates
```

| 같은 오류, 다른 조건 | 종료 코드 | 근거 |
| --- | --- | --- |
| 요금표 없음 | 0 | 오류가 있는데도 `OK (skipped=1)` |
| 요금표 있음 | 1 | `AssertionError: 501 != 500` |

두 번째 실패는 의도한 결과입니다. 어떤 실행이 오류를 잡을 수 있었는지, 그 이유가 무엇인지 에이전트에게 물어보세요. [CI](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml)가 네 가지 결과를 모두 확인합니다. 이 예제는 테스트 러너의 동작을 보여 줍니다. 에이전트의 답변은 달라질 수 있습니다.

## unittest만의 문제가 아닙니다

반드시 실패하는 검사가 든 테스트 하나를 건너뛰도록 표시하고 러너 8개에서 실행했습니다.

| 러너 | 출력 | 종료 코드 |
| --- | --- | ---: |
| `python -m unittest` (Python 3.13.18) | `OK (skipped=1)` | 0 |
| pytest 9.1.1 | `1 skipped` | 0 |
| Jest 30.5.2 | `Tests: 1 skipped, 1 total` | 0 |
| Vitest 5.1.2 | `Tests 1 skipped (1)` | 0 |
| Mocha 12.0.3 | `0 passing`, `1 pending` | 0 |
| `node --test` (Node.js 22.24.0) | `pass 0`, `skipped 1` | 0 |
| `go test` (Go 1.27.5) | `ok` | 0 |
| `cargo test` (Cargo 1.97.0) | `test result: ok. 0 passed; 0 failed; 1 ignored` | 0 |

모두 정상 동작입니다. 종료 코드 0은 실패한 테스트가 없다는 뜻입니다. 무언가를 확인했다는 뜻은 아닙니다. 2026년 12월 22일 Linux에서 기본 설정으로 확인했고, [테스트 파일과 명령, 건너뛴 테스트를 드러내는 방법](docs/skipped-runs.md)을 정리해 두었습니다.

## 상황에 맞는 스킬

| 이럴 때 | 스킬 | 받는 결과 |
| --- | --- | --- |
| 수정이 맞는지 확인할 때 | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | 커밋, 명령, 결과, 건너뛴 테스트, 남은 공백 |
| PR을 검토할 때 | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | 바뀐 파일, 테스트 수정, 민감한 경로, 실행 근거 |
| 여러 에이전트에 작업을 나눌 때 | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | 병렬 작업, 겹치는 파일, 통합 순서 |
| 두 설명 중 하나를 가려낼 때 | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | 출처, 엇갈리는 근거, 남은 질문 |
| 무엇부터 할지 모를 때 | [using-adaptorch](skills/using-adaptorch/SKILL.md) | 질문에 답하는 데 필요한 가장 작은 검사 |

5개를 모두 설치하려면 `npx skills add dmae97/adaptorch-skills`를 실행합니다.

## 다른 도구가 맞는 경우

- **에이전트 없이 모든 PR을 자동으로 점검하고 싶다면** GitHub Action인 [AdaptOrch PR Guard](https://github.com/dmae97/adaptorch-action)를 쓰세요. 테스트 없이 소스만 바뀌었거나 테스트 파일이 줄어들면 경고합니다.
- **새 테스트가 필요하다면** 이 스킬은 맞지 않습니다. 근거를 확인할 뿐 테스트를 작성하지는 않습니다.
- **코드가 옳다는 증명이 필요하다면** 어떤 스킬로도 얻을 수 없습니다. 통과한 검사 하나는 그 경우 하나만 보여 줍니다.
- **격리된 실행 환경이 필요하다면** 따로 마련해야 합니다. 테스트는 에이전트의 권한으로 실행됩니다.

## 선택해서 쓰는 로컬 도구

스킬은 Markdown 문서라서 아래 도구 없이도 동작합니다. 기계가 읽을 수 있는 판정이 필요하면 저장소를 복제한 뒤 Python 3.10 이상에서 실행하세요. 표준 라이브러리만 사용합니다.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

첫 명령은 `pass`를 반환합니다. 두 번째는 `all_skipped`를 이유로 `inconclusive`를 반환하고 종료 코드 2로 끝납니다.

| 궁금한 점 | 도구 |
| --- | --- |
| 고른 unittest가 실제로 실행됐고 그동안 코드가 그대로였나? | [`check_run.py`](docs/check-run.md) |
| pytest, Vitest, Jest, Go, Cargo의 JUnit XML이 무엇을 뒷받침하나? | [`junit_evidence.py`](docs/junit-evidence.md) |
| 이전 실행이나 CI 결과가 지금 커밋에도 유효한가? | [`evidence.py`](docs/evidence.md) |
| 로컬 변경이 테스트, 워크플로, 자격 증명 패턴을 건드렸나? | [`pr_guard.py`](docs/pr-guard.md) |
| 어떤 작업을 여러 에이전트가 동시에 고쳐도 되나? | [`plan.py`](docs/plan.md) |
| 두 설명의 근거가 서로 독립적인가? | [`synthesize.py`](docs/synthesize.md) |

설명만 보고 스킬을 고르는 실험은 [예시 요청 30개](docs/selection.md)로 해 봤습니다. 에이전트는 [JSON 목록](catalog.json)이나 [`llms.txt`](llms.txt)도 읽을 수 있습니다.

## 무엇이 어디에서 실행되나

- **설치**하면 스킬 문서와 화면 표시용 정보가 복사됩니다. 훅, 워크플로, 원격 연결은 추가되지 않습니다. 설치 도구와 에이전트의 네트워크 및 데이터 설정은 각각 따로 적용됩니다.
- **검사**는 저장소의 테스트 러너를 에이전트가 이미 가진 권한으로 실행합니다. 테스트는 파일을 읽고 네트워크에 접근할 수 있으니 신뢰하는 코드에서만 쓰세요. 글로 쓴 요약은 독립적인 증거가 아닙니다.
- **원격 작업**은 선택 사항입니다. `adaptorch-synthesize`만 이미 연결해 둔 [AdaptOrch](https://adaptorch.com/?utm_source=adaptorch-skills&utm_medium=readme&utm_campaign=skills)를 쓸 수 있고, 전송 대상과 자료, 비용 한도를 먼저 승인해야 합니다. `adaptorch-pr-guard`는 읽기 전용 GitHub Action을 추가할지 한 번 물어볼 수 있습니다.

## 아무것도 검사하지 않은 초록불을 봤다면

[작은 재현 예제](CONTRIBUTING.md)를 보내 주세요. 러너 버전과 민감한 내용을 지운 요약이면 충분합니다. 고객 코드와 로그 원문은 올리지 말아 주세요.

[설치 및 사용 조건](LICENSE)에 따라 개인과 조직 내부에서 무료로 설치하고 사용할 수 있습니다. 파일을 재배포하지 말고 저장소 링크를 공유해 주세요.
