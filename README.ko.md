# AdaptOrch Skills

**에이전트가 테스트를 통과했대. 코드를 고친 걸까, 테스트를 고친 걸까?**

[English](README.md) · [테스트 게이트](docs/test-gate.md) · [Stop hook](docs/stop-hook.md) · [Codex 사용 예](docs/codex.md) · [스킬 목록](catalog.json) · [사례 제보](CONTRIBUTING.md)

![python -m unittest는 OK라고 한다. 게이트는 REVIEW라고 하고 다시 쓴 테스트의 옛 줄과 새 줄을 보여 준다.](docs/test-gate.svg)

그림은 아래 명령이 실제로 출력하는 내용이야. Git, Python 3.10 이상, [uv](https://docs.astral.sh/uv/)만 있으면 되고 계정이나 API 키는 필요 없어.

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --demo
```

`--demo`를 빼면 지금 프로젝트의 변경을 판정해. 기준 커밋과 테스트 명령은 게이트가 찾고, 직접 적어도 돼.

```sh
uvx --from git+https://github.com/dmae97/adaptorch-skills@v1.3.0 adaptorch-gate --base origin/main -- npm test
```

종료 코드 0만으로는 알 수 없는 세 가지에 답해.

| 질문 | 확인하는 방법 |
| --- | --- |
| 테스트가 실제로 실행됐나? | 테스트마다 결과를 읽어. 전부 건너뛴 실행은 통과로 치지 않아. |
| 그대로 두면 실패할 테스트를 이 변경이 숨기거나 건너뛰거나 다시 썼나? | 새 코드에 기준 커밋의 테스트 파일, 스냅샷, 목을 되돌려 놓고 같은 명령을 다시 돌린 뒤 테스트별로 비교해. |
| 새 테스트가 이 변경을 보여 주나? | 새로 쓰거나 고친 테스트를 옛 코드에서 돌려 실패하는 개수를 세. |

pytest, unittest, Vitest, Jest, `node --test`, Mocha, Bun, Deno, Go는 `npm test` 뒤에 있어도 설정 없이 읽어. 다른 러너를 쓰거나, 명령이 테스트 보고서를 남기지 않았다고 게이트가 말하면 `--report`로 JUnit 파일을 알려 주면 돼. [동작 방식, 측정 결과, 놓치는 것](docs/test-gate.md)(영문)

| 쓰는 곳 | 방법 |
| --- | --- |
| 코딩 에이전트 안에서 | [스킬 설치](#스킬-하나로-시작하기). 게이트가 함께 들어가 |
| push하기 전마다 | [pre-commit 훅](docs/test-gate.md#before-each-push) |
| Claude Code가 멈추려 할 때마다 | [Stop hook](docs/stop-hook.md) |
| PR에서 | [GitHub Action](https://github.com/dmae97/adaptorch-action)의 `test-gate` |

## 스킬 하나로 시작하기

프로젝트 폴더에서 Node.js 22.20 이상으로 실행해. 명령에 적힌 버전이 우리 CI가 시험하는 설치 도구 버전이야.

```sh
npx skills@1.11.0 add dmae97/adaptorch-skills --skill adaptorch-verify
```

설치할 에이전트를 선택하고 신뢰하는 프로젝트에서 이렇게 요청해 봐.

> adaptorch-verify로 지금 변경한 부분을 확인해 줘. 관련 테스트를 한 번 실행하고, 통과한 항목과 건너뛴 항목, 근거가 부족한 부분을 나눠서 알려 줘.

Claude Code 2.1.275 이상(VS Code에서는 2.1.353 이상)이면 `/plugin install adaptorch-skills --marketplace dmae97/adaptorch-skills`로 다섯 스킬을 플러그인으로 한 번에 설치할 수 있어.

전체 목록은 `npx skills@1.11.0 add dmae97/adaptorch-skills --list`로 볼 수 있어. 전체 설치는 `--list`를 빼고 실행해. Codex는 `-a codex`, Cursor는 `-a cursor` 옵션으로 직접 지정할 수 있어.

## 성공으로 끝난 두 실행의 차이

Git과 Python 3.10 이상이 있으면 빈 폴더에서 [배송비 예제](examples/test_shipping.py)를 실행해 봐. Python 실행 파일이 `python3`라면 명령도 그에 맞춰 바꿔 줘.

```sh
git clone https://github.com/dmae97/adaptorch-skills.git
cd adaptorch-skills
python -m unittest -v examples.test_shipping.MissingRates
python -m unittest -v examples.test_shipping.WithRates
```

| 실행 | 종료 코드 | 실제로 확인한 내용 |
| --- | --- | --- |
| MissingRates | 0 | 요금표가 없어 유일한 테스트를 건너뜀 |
| WithRates | 0 | 일반 배송비가 500센트인지 확인하고 통과 |

첫 실행은 `OK (skipped=1)`로 끝나. 여기서 배송비 검증이 끝났다고 말하면 근거가 부족해. 두 번째 실행에서도 특급 배송비는 확인하지 않았어.

### 배송비를 1센트 틀리게 바꾸면?

[오류 재현 예제](examples/one_cent.py)는 실행 중 메모리에서만 반환값에 1센트를 더해. 저장소 파일은 그대로 유지돼.

```sh
python -m examples.one_cent -v MissingRates
python -m examples.one_cent -v WithRates
```

첫 명령은 오류가 있어도 테스트를 건너뛰어 종료 코드 0을 반환해. 두 번째는 `501 != 500`으로 실패하고 종료 코드 1을 반환해. 두 번째 실패는 의도한 결과야.

에이전트에게 어떤 실행이 오류를 잡았고 그 이유가 무엇인지 물어봐. [자동 검사](https://github.com/dmae97/adaptorch-skills/actions/workflows/check.yml)는 네 가지 실행 결과와 문서 링크, 스킬 목록을 확인해. 에이전트의 실제 응답은 모델과 환경에 따라 달라질 수 있어.

## 상황별 사용법

| 스킬 | 요청 예시 |
| --- | --- |
| [using-adaptorch](skills/using-adaptorch/SKILL.md) | 지금 작업을 확인하는 데 꼭 필요한 검사만 골라 줘. |
| [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | 마지막 수정 이후 테스트한 항목과 누락된 항목을 구분해 줘. |
| [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | 동시에 수정해도 되는 파일과 먼저 정해야 할 인터페이스를 나눠 줘. |
| [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | PR의 테스트 파일 변경과 실제 테스트 실행 증거를 대조해 줘. |
| [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | 원인 후보 두 가지 중 어느 쪽이 맞는지 가려낼 근거와 반례를 찾아 줘. |

## 내 프로젝트에서 쓰려면?

스킬 설치로는 Markdown 지침과 화면 표시용 설정이 추가돼. `adaptorch-verify`에는 파이썬 파일 하나, [테스트 게이트](skills/adaptorch-verify/scripts/test_gate.py)도 함께 들어가. 아래 도구는 저장소를 따로 복제해서 사용해. Python 3.10 이상과 Git이 필요해. 신뢰하는 복제본에서 첫 두 명령을 실행하면 실제 테스트를 한 번씩 돌려. 두 번째 명령은 의도대로 종료 코드 2를 반환해.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

| 확인할 내용 | 방법 |
| --- | --- |
| 이번 변경이 실패하는 테스트를 숨기거나 기대값을 고쳤나? | `adaptorch-verify`에 든 [테스트 게이트](skills/adaptorch-verify/scripts/test_gate.py)가 변경된 코드로 명령을 돌리고, base의 테스트 파일로 한 번 더 돌려서 테스트별로 비교해. pytest, unittest, Vitest, Jest, `node --test`, Mocha, Bun, Deno, Go는 설정 없이 읽어. |
| 테스트가 사라졌을 때 Claude Code를 되돌려 보낼 수 있나? | 직접 추가하는 [Stop 훅](docs/stop-hook.md)으로 할 수 있어. |
| 테스트 도중 코드가 바뀌었나? | [실행 도구](docs/check-run.md)가 시작과 종료 시점의 Git 커밋과 추적 파일 상태를 대조해. 모두 건너뛰면 `all_skipped`로 남겨. |
| pytest·vitest·jest·Go·Cargo XML도 확인할 수 있나? | [JUnit XML 어댑터](docs/junit-evidence.md)가 `--snapshot-only` 스냅샷과 함께 보고서를 안전하게 파싱해 판정해. |
| 기존 CI 결과로 검증할 수 있나? | [JSON 판정기](docs/evidence.md)가 제공한 기록의 시점과 테스트 ID, 건수를 대조해. 기록의 출처는 별도로 확인해야 해. |
| API 키 없이 로컬 PR diff를 점검할 수 있나? | [로컬 PR 가드](docs/pr-guard.md)가 변경 규모, 테스트 수정, 민감/CI 경로, 자격 증명 패턴, `--evidence` 최신성을 오프라인으로 확인해. |
| 어떤 작업을 동시에 맡겨도 되나? | [DAG 플래너](docs/plan.md)가 파일 충돌, CPM 임계 경로, 충돌 클리크 하한, 중복 의존성, 토폴로지, 비동기 타임라인을 계산해. 실제 에이전트를 실행하지는 않아. |
| 두 가설의 근거가 정말 독립적인가? | [주장 대조기](docs/synthesize.md)가 동일 모델·파생 출처를 하나로 묶고 판별 실험이 필요한 경쟁 가설을 표시해. |
| 에이전트가 어떤 스킬을 선택하나? | 스킬 이름을 직접 지정할 수 있어. [선택 실험](docs/selection.md)에서 이름과 설명을 보고 고른 결과를 비교했고, [텍스트 색인](llms.txt)에 각 스킬과 실행 문서를 연결했어. |

## 실행 범위와 권한

- 설치 도구는 스킬을 내려받아. 자동 실행 훅, GitHub 워크플로, 원격 MCP 연결은 들어 있지 않아. Claude Code 플러그인도 같은 다섯 스킬만 더해. 저장소 전체가 디스크에 복사되지만 `tools/`, `checks/`, `tests/`, `examples/`에서 저절로 실행되는 것은 없어. 설치 도구와 에이전트의 네트워크 정책은 각각 적용돼.
- 에이전트는 사용자가 허용한 권한으로 프로젝트 명령을 실행해. 테스트가 파일이나 네트워크에 접근할 수 있으니 신뢰하는 코드만 실행해. 요약문만으로 독립 검증 여부를 입증할 수는 없어.
- [GitHub Action](https://github.com/dmae97/adaptorch-action) (v1.3.0)과 [AdaptOrch MCP](https://github.com/dmae97/Adaptorch-MCP)는 선택 연동이야. [AdaptOrch](https://adaptorch.com) 원격 비교를 사용하려면 전송 대상과 자료, 비용 한도를 먼저 승인해야 해.

## AI 코딩 에이전트용 안내 (Claude Code, Codex, Cursor, Copilot, OpenCode)

```sh
npx skills@1.11.0 add dmae97/adaptorch-skills
```

| 요청 의도 | 스킬 | 오프라인 CLI | 종료 코드 |
| --- | --- | --- | --- |
| 시작할 워크플로 선택 | [using-adaptorch](skills/using-adaptorch/SKILL.md) | — | — |
| 수정 검증, 건너뛰거나 숨기거나 고쳐 쓴 테스트 탐지 | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | 설치된 스킬 폴더에서 `python scripts/test_gate.py --base origin/main -- <테스트 명령>` | `0` 통과, `1` 실패, `2` 보류/확인 필요, `3` 실행 불가 |
| 병합 전 로컬 PR diff 점검 | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | `python tools/pr_guard.py --repo . --base origin/main` | `0` 정상, `1` 차단, `2` 오류 |
| 공유 파일 충돌 없는 병렬 계획 | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | `python tools/plan.py --input tasks.json` | `0` 계획, `2` 순환/무효 |
| 경쟁 가설·근거 출처 대조 | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | `python tools/synthesize.py --input claims.json` | `0` 보고서, `2` 순환/무효 |

기계 판독 색인: [catalog.json](catalog.json) · [llms.txt](llms.txt) · [adaptorch.com/llms.txt](https://adaptorch.com/llms.txt).

## 대신하지 않는 것

이 점검은 무엇이 실행됐고 변경이 테스트를 어떻게 바꿨는지 알려 줘. 코드를 대신 읽어 주지는 않으니 린터, 리뷰어, 쓰던 리뷰 봇은 그대로 두면 돼. 수정이나 테스트를 다른 방식으로 확인하는 도구는 [여기](docs/test-gate.md#other-tools)(영문)에 적어 뒀어.

## 자주 묻는 질문

**건너뛴 테스트를 통과했다고 보고하는 문제를 어떻게 막나?**
[adaptorch-verify](skills/adaptorch-verify/SKILL.md)를 설치하고 에이전트가 `scripts/test_gate.py`를 돌리게 해. 실행된 테스트가 없거나, base의 테스트가 더는 돌지 않는데 통과하지도 못하거나, 기대값을 고쳐서만 통과하면 종료 코드 `2`를 반환해.

**코드를 외부로 보내거나 API 키가 필요한가?**
아니오. 5개 Markdown 스킬과 테스트 게이트, 6개 Python stdlib 도구는 모두 로컬에서 오프라인으로 동작해.

**개인정보 처리방침과 문의처는?**
스킬과 테스트 게이트는 아무것도 수집하지 않아. [개인정보 처리방침](https://adaptorch.com/privacy)은 따로 운영하는 AdaptOrch 호스팅 서비스에 적용돼. 질문과 문제는 [이슈](https://github.com/dmae97/adaptorch-skills/issues)에 남겨 줘.

**AdaptOrch PR Guard GitHub Action과는 어떻게 연계하나?**
로컬 에이전트에서는 `adaptorch-skills`로 계획·검증·출처 대조를 수행하고, CI에서는 [dmae97/adaptorch-action](https://github.com/dmae97/adaptorch-action)으로 PR 크기·모듈 의존성 웨이브·CI 워크플로 위험·SARIF 2.1.0을 자동 점검해.

비슷한 사례가 있다면 [재현 방법](CONTRIBUTING.md)을 남겨 줘. 고객 코드와 로그 원문은 올리지 말아 줘.

[ClassicMate Installation and Use License 라이선스](LICENSE) · Copyright (c) 2026 ClassicMate.
