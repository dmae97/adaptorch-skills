# AdaptOrch Skills

**에이전트가 테스트를 통과했다고 했을 때, 실제로 어떤 조건을 검사했을까?**

[English](README.md) · [검증 스킬 원문](skills/adaptorch-verify/SKILL.md) · [Codex 사용 예](docs/codex.md) · [스킬 목록](catalog.json) · [사례 제보](CONTRIBUTING.md)

![두 Python 명령 모두 종료 코드가 0이다. 왼쪽은 테스트를 건너뛰었고 오른쪽은 배송비 500센트를 확인했다.](docs/shipping.svg)

코딩 에이전트가 현재 Git 변경과 테스트 실행 결과를 대조하도록 돕는 Markdown 스킬 5개를 담았어. 로컬 검증에는 AdaptOrch 계정, API 키, MCP 서버가 필요 없어.

## 스킬 하나로 시작하기

Node.js와 npm이 있는 환경에서 프로젝트 폴더를 열고 실행해. 설치를 확인한 `skills@1.11.0`은 Node.js 22.20 이상이 필요해.

```sh
npx skills add dmae97/adaptorch-skills --skill adaptorch-verify
```

설치할 에이전트를 선택하고 신뢰하는 프로젝트에서 이렇게 요청해 봐.

> adaptorch-verify로 지금 변경한 부분을 확인해 줘. 관련 테스트를 한 번 실행하고, 통과한 항목과 건너뛴 항목, 근거가 부족한 부분을 나눠서 알려 줘.

전체 목록은 `npx skills add dmae97/adaptorch-skills --list`로 볼 수 있어. 전체 설치는 `--list`를 빼고 실행해. Codex는 `-a codex`, Cursor는 `-a cursor` 옵션으로 직접 지정할 수 있어.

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

스킬 설치로는 Markdown 지침과 화면 표시용 설정이 추가돼. 아래 도구는 저장소를 따로 복제해서 사용해. Python 3.10 이상과 Git이 필요해. 신뢰하는 복제본에서 첫 두 명령을 실행하면 실제 테스트를 한 번씩 돌려. 두 번째 명령은 의도대로 종료 코드 2를 반환해.

```sh
python tools/check_run.py examples.test_shipping.WithRates
python tools/check_run.py examples.test_shipping.MissingRates
python tools/plan.py --input examples/tasks.json
```

| 확인할 내용 | 방법 |
| --- | --- |
| 테스트 도중 코드가 바뀌었나? | [실행 도구](docs/check-run.md)가 시작과 종료 시점의 Git 커밋과 추적 파일 상태를 대조해. 모두 건너뛰면 `all_skipped`로 남겨. |
| pytest·vitest·jest·Go·Cargo XML도 확인할 수 있나? | [JUnit XML 어댑터](docs/junit-evidence.md)가 `--snapshot-only` 스냅샷과 함께 보고서를 안전하게 파싱해 판정해. |
| 기존 CI 결과로 검증할 수 있나? | [JSON 판정기](docs/evidence.md)가 제공한 기록의 시점과 테스트 ID, 건수를 대조해. 기록의 출처는 별도로 확인해야 해. |
| API 키 없이 로컬 PR diff를 점검할 수 있나? | [로컬 PR 가드](docs/pr-guard.md)가 변경 규모, 테스트 수정, 민감/CI 경로, 자격 증명 패턴, `--evidence` 최신성을 오프라인으로 확인해. |
| 어떤 작업을 동시에 맡겨도 되나? | [DAG 플래너](docs/plan.md)가 파일 충돌, CPM 임계 경로, 충돌 클리크 하한, 중복 의존성, 토폴로지, 비동기 타임라인을 계산해. 실제 에이전트를 실행하지는 않아. |
| 두 가설의 근거가 정말 독립적인가? | [주장 대조기](docs/synthesize.md)가 동일 모델·파생 출처를 하나로 묶고 판별 실험이 필요한 경쟁 가설을 표시해. |
| 에이전트가 어떤 스킬을 선택하나? | 스킬 이름을 직접 지정할 수 있어. [선택 실험](docs/selection.md)에서 이름과 설명을 보고 고른 결과를 비교했고, [텍스트 색인](llms.txt)에 각 스킬과 실행 문서를 연결했어. |

## 실행 범위와 권한

- 설치 도구는 스킬을 내려받아. 자동 실행 훅, GitHub 워크플로, 원격 MCP 연결은 별도로 설정해야 해. 설치 도구와 에이전트의 네트워크 정책은 각각 적용돼.
- 에이전트는 사용자가 허용한 권한으로 프로젝트 명령을 실행해. 테스트가 파일이나 네트워크에 접근할 수 있으니 신뢰하는 코드만 실행해. 요약문만으로 독립 검증 여부를 입증할 수는 없어.
- [GitHub Action](https://github.com/dmae97/adaptorch-action) (v1.2.1)과 [AdaptOrch MCP](https://github.com/dmae97/Adaptorch-MCP)는 선택 연동이야. [AdaptOrch](https://adaptorch.com) 원격 비교를 사용하려면 전송 대상과 자료, 비용 한도를 먼저 승인해야 해.

## AI 코딩 에이전트용 안내 (Claude Code, Codex, Cursor, Copilot, OpenCode)

```sh
npx skills add dmae97/adaptorch-skills
```

| 요청 의도 | 스킬 | 오프라인 CLI | 종료 코드 |
| --- | --- | --- | --- |
| 시작할 워크플로 선택 | [using-adaptorch](skills/using-adaptorch/SKILL.md) | — | — |
| 수정 검증·건너뜀·오래된 실행 탐지 | [adaptorch-verify](skills/adaptorch-verify/SKILL.md) | `python tools/check_run.py ...` / `tools/junit_evidence.py` | `0` 통과, `1` 실패, `2` 보류/무효 |
| 병합 전 로컬 PR diff 점검 | [adaptorch-pr-guard](skills/adaptorch-pr-guard/SKILL.md) | `python tools/pr_guard.py --repo . --base origin/main` | `0` 정상, `1` 차단, `2` 오류 |
| 공유 파일 충돌 없는 병렬 계획 | [adaptorch-dag-plan](skills/adaptorch-dag-plan/SKILL.md) | `python tools/plan.py --input tasks.json` | `0` 계획, `2` 순환/무효 |
| 경쟁 가설·근거 출처 대조 | [adaptorch-synthesize](skills/adaptorch-synthesize/SKILL.md) | `python tools/synthesize.py --input claims.json` | `0` 보고서, `2` 순환/무효 |

기계 판독 색인: [catalog.json](catalog.json) · [llms.txt](llms.txt) · [adaptorch.com/llms.txt](https://adaptorch.com/llms.txt).

## 비교: AdaptOrch Skills vs 일반 프롬프트 · 호스팅 PR 봇

| 항목 | AdaptOrch Skills | 일반 프롬프트 | 호스팅 LLM PR 봇 |
| --- | --- | --- | --- |
| API 키·계정 필요 여부 | 불필요 (오프라인) | 호스트 의존 | 대개 필요 |
| 런타임 의존성 | Python 3.10+ stdlib만 | 없음 | 외부 SaaS/토큰 |
| 건너뛴·빈·오래된 테스트 차단 | 예 (`check_run.py`, `junit_evidence.py`) | 아니오 | 아니오 |
| 충돌 클리크 DAG 스케줄링 | 예 (`plan.py`, `barrier_overhead >= 0`) | 아니오 | 아니오 |
| 모델 에코체임버 출처 중복 제거 | 예 (`synthesize.py`) | 아니오 | 아니오 |
| Zero-Source diff 요약·19종 시크릿 규칙 | 예 (`pr_guard.py`) | 아니오 | 코드 외부 전송 |

## 자주 묻는 질문

**건너뛴 테스트를 통과했다고 보고하는 문제를 어떻게 막나?**
[adaptorch-verify](skills/adaptorch-verify/SKILL.md)와 `tools/check_run.py`(unittest) 또는 `tools/junit_evidence.py`(pytest·vitest·jest·Go·Cargo JUnit XML)를 함께 써. 건너뛴 항목이나 스냅샷 불일치가 있으면 종료 코드 `2`를 반환해.

**코드를 외부로 보내거나 API 키가 필요한가?**
아니오. 5개 Markdown 스킬과 6개 Python stdlib 도구는 모두 로컬에서 오프라인으로 동작해.

**AdaptOrch PR Guard GitHub Action과는 어떻게 연계하나?**
로컬 에이전트에서는 `adaptorch-skills`로 계획·검증·출처 대조를 수행하고, CI에서는 [dmae97/adaptorch-action](https://github.com/dmae97/adaptorch-action)으로 PR 크기·모듈 의존성 웨이브·CI 워크플로 위험·SARIF 2.1.0을 자동 점검해.

비슷한 사례가 있다면 [재현 방법](CONTRIBUTING.md)을 남겨 줘. 고객 코드와 로그 원문은 올리지 말아 줘.

[사용 조건](LICENSE)에 따라 개인과 조직 내부에서 설치 및 사용할 수 있어. 다른 사람에게 소개할 때는 파일 재배포 없이 저장소 링크를 공유해 줘.
