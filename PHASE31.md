# Phase 3.1 · 답변 한 건을 관련 작업에 전달하기

`phase-3.1`은 [2.4 실행 안정화](PHASE24.md)와 [3.0 사양 분석](PHASE30.md)을 포함한다. 기존 화면에서 필수 질문에 답하고 작업을 실행할 수 있다. 모듈별 배정, 영향 미리보기, 요구사항 추적은 아래 명령과 로컬 API로 제공한다.

## 처음 확인할 때

Zsh 또는 Git Bash에서 기존 Conductor 저장소를 연다. 처음 한 번만 별도 작업 폴더를 만든다.

```bash
git fetch origin
git worktree add -b phase-3.1 --track ../Conductor-3.1 origin/phase-3.1
cd ../Conductor-3.1
python -BS tests/phase31.py --all
```

이미 새 작업 폴더에 있다면 `git pull --ff-only` 후 마지막 명령만 실행한다. 임시 폴더와 합성 자료만 사용한다. Python 3.9 이상이면 되고 모델 연결, PDF 도구, Node.js는 필요 없다. Windows에서는 W1~W6, 2.4의 9개, S1~S4, T1~T5가 모두 O인지 확인한다. 다른 OS에서는 W6을 건너뛴다. [판정 기준](VALIDATION.md)

## 화면에서 직접 확인하기

```bash
python conductor.py assign --sample
python conductor.py -w demo-trace serve
```

첫 명령은 빈 `demo-trace`에 Beacon 두 버전의 합성 판독본, 모듈 5개, 연습용 C 파일을 준비한다. 이미 준비했다면 두 번째 명령만 실행한다. 기존 연습을 유지하며 새로 시작하려면 두 명령에 동일한 새 경로를 `-w`로 지정한다.

1. Beacon에서 **SignalRx**를 연다. 2쪽 RX-030의 400 ms와 500 ms가 충돌한다. 출력 RxValid를 받는 **LightCtrl**도 같은 답변을 기다린다. 코디네이터는 공유 질문을 한 건으로 센다. 두 작업을 오가면 같은 질문의 입력 초안이 이어진다.
2. 연습 답변 `400 ms`와 근거 `합성 예시`를 입력한다. 자동으로 표시되는 **SignalRx**와 **LightCtrl**의 작업과 파일을 확인한 뒤 **답만 저장**을 누른다. 대상이 바뀌면 **바뀐 대상 확인**을 눌러야 저장된다. 별도 **결정 전달**로 남긴 일반 결정은 필수 질문을 해제하지 않는다.
3. 두 작업은 시작 전으로 이동하고 Dimmer는 처음부터 실행 가능하다. DoorLock의 그림과 MirrorCtrl의 동작 시간 질문은 유지된다. 새로고침해 확인한다.
4. 아래 명령은 별도 터미널에서 같은 폴더를 기준으로 실행한다. `D01`은 처음 저장한 결정 번호다. 실제 번호가 다르면 바꾼다.

```bash
python conductor.py -w demo-trace run F01 --decision D01
python conductor.py -w demo-trace trace RX-030
```

SignalRx와 LightCtrl만 실행한다. 완료된 모듈부터 일반 코드 리뷰를 진행한다. `trace`에서 이전·현재 쪽, 질문, 결정 원문과 근거, 대상 파일, 실행별 적용 결정, 실제 변경 파일, 검증과 리뷰를 대조한다. 모의 실행은 차량 코드의 동작을 검증하지 않는다. 전체 리뷰 전문은 `status --run R0002`처럼 실제 리뷰 번호로 연다.

## 사양 분석에서 구현까지

[3.0 안내](PHASE30.md)에 따라 분석한 작업 폴더를 사용한다. 예시의 `workspace`, `A01`, 모듈과 경로는 실제 값에 맞춘다. 같은 코디네이터에 분석이 여러 개라면 최근 선택을 사용한다. 특정 판독본은 `--study S…`로 고정한다.

```bash
python conductor.py -w workspace study --area A01
python conductor.py -w workspace assign --area A01 \
  --file SignalRx/SignalRx.c --file LightCtrl/LightCtrl.c \
  --context LightCtrl/LightCtrl.h
python conductor.py -w workspace answer Q001 --area A01
python conductor.py -w workspace trace RX-030 --area A01
```

- `--file`은 수정할 파일, `--context`는 읽기 전용 파일이다. `work/` 아래 모듈명부터 `/`로 쓴다. 실제 파일을 미리 준비한다. 누락 파일은 등록 전에 표시하며 실행 전에 다시 검사한다.
- 한 번에 여러 모듈을 고를 수 있다. 모듈별 기본 범위는 해당 모듈 전체다. `--focus LightCtrl/LC-011`처럼 범위를 좁힐 수 있다. 범위에 공통 규칙, 역할과 명시적으로 연결되는 인터페이스·송신 측 규칙이 더해진다. 같은 모듈의 별도 작업은 다시 배정한다.
- `answer`는 대상과 원문을 먼저 보여 준다. 답과 근거를 적고 `y`로 확정한다. 담당자에게 자동 발송하지 않는다. 배정 전 답변도 허용한다. 나중에 같은 분석과 질의에 연결한 작업은 최신 결정을 이어받는다. 기존 일반 작업은 모듈명이 같아도 자동 연결되지 않는다.
- 필수 질문이 모두 해결되어야 실행할 수 있다. 선택 질문은 `answer`로 따로 처리한다. 연결을 확인할 수 없는 경우 `영향 미확인`으로 표시한다. `--accept-unknown`은 확인된 범위만 승인하며 미확인 작업은 그대로 둔다.
- `assign`과 `answer`는 등록만 한다. 실사용은 사내 경유 설정을 먼저 검증한 다음 `python conductor.py -w workspace --live run F01 --decision D01`처럼 명시적으로 지시한다. 이 명령은 해당 기능에서 현재 결정이 적용되며 아직 그 결정으로 실행하지 않은 실행 가능·재검토 작업만 선택한다. 완료·실패한 동일 요청의 자동 재시도는 없다.
- `--json` 또는 비대화 환경에서는 미리보기만 한다. `answer`는 `--answer`와 `--source`를 모두 넣어야 저장 가능한 미리보기가 된다. 확인 후 동일 인수에 `--confirm`과 받은 `stamp`를 추가한다. 실제 업무 답변이 셸 기록에 남지 않도록 대화형 입력을 권장한다.

## 답변을 바꿀 때

```bash
python conductor.py -w demo-trace answer Q001 --replaces D01
python conductor.py -w demo-trace trace RX-030
python conductor.py -w demo-trace run F01 --decision D02
```

1. 연습 답변을 `500 ms`로 바꾼다. 이전 값은 D01에 남고 D02가 대체한다. 영향 대상의 이전 완료 결과가 재검토로 바뀐다.
2. 대기 중인 이전 요청은 모델 호출 전에 중단한다. 실행 중 변경은 `decisionChanged`로 알려 준다. 이전 기준의 결과는 원본에 적용하지 않고 비교 가능한 사본을 남긴다. 사용자가 확인한 뒤 새 실행을 요청한다.
3. 사양 본문이나 버전이 바뀌면 기존 연결의 실행과 이전 사본 적용을 중단한다. 새로 분석하고 현재 분석에서 배정한다. `trace RX-030 --study S…`로 당시 기록을 확인할 수 있다. 번호가 같은 다른 분석의 결정을 자동 승계하지 않는다.

## 화면 연결 규칙

모든 요청은 기존 루프백 서버의 Origin과 제어 토큰 검사를 거친다. `POST /api/trace`에 분석 번호 `study`와 아래 항목을 보낸다. `area`는 선택 항목이며 제공하면 소속도 대조한다.

| 조회 | 추가 입력 예시 | 확인할 결과 |
| --- | --- | --- |
| `op: "plan"` | `{"modules":[{"module":"LightCtrl","files":["LightCtrl.c"],"focus":["LC-030"]}]}` | 배정 범위 `basis`, 적용 결정, 필수 미답변 `pending`, 준비할 파일 `missing` |
| `op: "impact"` | `{"question":"Q001","answer":"400 ms","source":"합성 예시"}` | 인용, 모듈, 작업, 파일, 최신 실행·대기, 이전 결정. 답과 근거를 모두 생략하면 조회만 가능 |
| `op: "trace"` | `{"requirement":"RX-030"}` | 현재 원문과 변경 이력, 질의, 결정, 실행별 검증, 연결된 리뷰. `stale`은 사양 원본 상태 |

- 저장할 때 `op`를 빼고 같은 입력과 `action`, 고유 `nonce`, `confirmed: true`, 조회한 `stamp`를 `POST /api/action`으로 보낸다. 배정은 `assignStudy`, 답변은 `answerQuestion`이다. 대체할 때 `replaces`, 확인된 범위만 승인할 때 `acceptUnknown: true`를 추가한다. 응답의 `tasks`가 대상이다. 상태가 달라진 경우 409를 처리하고 다시 보여 준다.
- `unassigned`는 관련 작업이 아직 없는 모듈, `unlinked`는 분석과의 연결이 없는 기존 작업이다. `uncertain`은 추가 확인이 필요함을 알린다. 파일명이 같은 경우에도 작업·요구사항 연결을 추정하지 않는다.
- `GET /api/state`의 작업에서 `basis.study`, `basis.version`, `basis.requirements`, `basis.retired`, `pendingQuestions`, `sourceChanged`를 읽는다. 필수 질의의 첫 항목은 기존 `question` 및 `source`에도 표시된다. 질문 카드에서 `decide`를 쓸 때는 `study`, `question` 번호, `answerTargets` 전체와 각 `stamp`를 전달한다. 답변 초안은 분석과 질의 번호로 구분한다.
- 결정의 `link`에는 분석·질의·대상 모듈·요구사항이 있다. 현황의 `confirmed_tasks`는 당시 확정한 작업, `tasks`는 사후 배정까지 포함한 연결이다. 각 실행의 `basis`와 `decisions`는 실행 당시 값이다.
- 요구사항 추적은 연결된 작업과 그 작업의 검증 기록을 보여 준다. 파일 전체 리뷰 통과로 개별 요구사항의 구현이나 SIL 통과를 추정하지 않는다. 리뷰 세션에는 선택한 코드만 전달한다.
