# Phase 2.4 실행 기록과 리뷰

이 브랜치는 2.4 엔진과 `conversation-first-ui`의 `aa056c2`를 통합했다. 스레드에 보류 사유와 리뷰 범위·미검증 항목을 표시한다. 개별 진행 이벤트는 API와 CLI에서 확인할 수 있다. 아래 표에는 후속 화면 작업을 위한 필드도 포함한다.

## Windows 점검

`python -BS tests/windows.py` 한 번으로 다음 여섯 항목과 기존 9개 시나리오를 실행한다. 임시 폴더와 모의 CLI만 사용한다. 실제 사내 연결이나 기존 작업 폴더는 열지 않는다. 오류가 나면 항목 번호와 O·X만 확인한다.

| 번호 | 확인하는 동작 |
| --- | --- |
| W1 | 한글·빈 인수·따옴표, CRLF, 긴 표준 입력과 양쪽 출력 동시 처리 |
| W2 | 프로세스 격리 실패 시 실행 차단, 셸 종료 뒤에도 자식 중지, 다른 실행 유지, 시간 초과 |
| W3 | 잠금 해제 시 파일 이동만 재시도, 잠금 지속·도중 편집 시 원본 또는 사용자 변경과 초안 보존 |
| W4 | 원본 이동 직후, 일부 파일 적용 후, 전체 반영 직후 강제 종료에서 복구 |
| W5 | 재시작 시 대기 작업 보류, 개별 중지·재개, 새 세션 인계 |
| W6 | Windows에서 실제로 대상 파일을 연 채 교체를 막고 해제한 경우와 계속 잠근 경우 비교 |

Windows에서는 W1~W6과 뒤의 9개 항목이 모두 O여야 한다. 다른 OS에서 W6은 SKIP이다. W2에 실패하면 Windows Job Object 사용 권한을 먼저 확인한다. 사내 CLI 승인, 서버 연결과 실제 세션의 중지·인계는 별도의 [현장 점검](VALIDATION.md)이다.

## 기존 9개만 점검하기

저장소 루트에서 다음 한 줄을 실행한다. Node.js, 실제 CLI, 모델 승인, 기존 작업 폴더가 필요 없다. Python 3.9 이상과 로컬 루프백 포트를 사용한다.

```sh
python -BS tests/phase24.py
```

임시 한글 경로에 합성 모듈과 모의 CLI를 만들고 종료할 때 정리한다. `A1-data`, `B1`, `A2-data`, `C1`, `C2`, `C3`, `R1-data`, `B2`, `B3` 옆에 모두 O가 나오면 통과다. 중간에 실패하면 마지막으로 통과한 번호와 오류 종류만 공유한다. `-data`는 화면에 필요한 데이터까지 확인한 항목이다.

기존 기록은 아래처럼 실행 번호로 조회한다. `demo`는 예시 작업 폴더다. 먼저 `status`의 `latest`와 `reviews`를 보고 번호를 바꾼다. 조회 중 모델을 호출하지 않는다.

```sh
python conductor.py -w demo status
python conductor.py -w demo status --run W0001
python conductor.py -w demo status --run R0003
```

W는 작업 실행, R은 독립 리뷰다. 실행 번호는 전체 작업 공간에서 발급하므로 모듈 순서와 무관하다. 결과에는 사용자 지시와 보고가 포함되므로 사내에서만 읽는다.

## 화면 개발용 예시

`python -BS tests/phase24.py --samples`로 같은 시험을 실행하면 `test-results/phase24/`에 여덟 개의 합성 JSON이 생긴다. 기존 사용자의 폴더를 읽지 않는다. 각 파일은 실제 `GET /api/state` 응답 한 건이다. Git에서는 제외한다.

| 파일 | 이 상태에서 확인할 것 |
| --- | --- |
| `registered.json` | 두 모듈과 네 작업. 같은 이름의 기존 샘플과 새 작업의 대화·입력·선택 분리 |
| `running.json` | 두 작업이 동시에 진행 중. 각각의 지시, 일회성 강도와 첫 이벤트가 있고 최종 보고는 없음 |
| `blocked.json` | LightCtrl 보류 원인과 다음 질문. SignalRx 모듈 리뷰만 완료 |
| `reviewed.json` | LightCtrl 재개와 기본 강도 복원. 모듈별 자동 리뷰 두 건 |
| `integrated.json` | 사용자가 두 모듈을 선택한 통합 리뷰 한 건 추가. 세 리뷰 모두 현행 |
| `changed.json` | SignalRx 수정 후 해당 모듈과 통합 리뷰만 이전 버전. LightCtrl 리뷰는 현행 |
| `stopped.json` | LightCtrl만 중지. SignalRx는 새 버전에서 지적 0건, 미검증 범위 존재 |
| `failed.json` | 중지 후 재개, 새 대화 인계, 중간 이벤트 없는 실행, 최종 응답 오류와 시간 초과 이력 |

## A · 모듈과 작업

- `workspace`와 `task.id`로 입력과 선택을 보관한다. 모듈명은 묶음에만 쓴다. 하위 행은 `feature`로 `features[].title`을 찾아 목표와 함께 구별한다. 배열 위치에 의존하지 않는다.
- 실행 대기 중인 항목은 `jobs[].state === "queued"`이다. 작업은 `job.task`, 리뷰는 `job.review_tasks`로 연결한다. 실행 후에는 `run.ticket`이 이전 `job.id`를 가리킨다. 대화의 `messages[].tasks`와 `messages[].run`을 유지한다.
- 작업이 `blocked`이면 `task.blocker`를 먼저 보여 준다. 최근 `history[0].report.remaining`에 필요한 결정이 있으면 별도로 표시한다. `stopped`는 사용자가 중지한 상태다. 중단·실패 사유는 `run.error`를 사용한다. 다른 작업의 완료나 지적 0건으로 보류 사유를 가리지 않는다.

## B · 요청, 진행, 결과

기존 로컬 인증과 `ETag`를 그대로 사용한다. `304`면 직전 상태를 유지한다. `tasks[].history`와 `reviews`는 각각 최신 실행이 앞에 있다. 둘을 합친 화면에서는 시각과 실행 번호로 순서를 정한다.

| 필드 | 의미와 표시 규칙 |
| --- | --- |
| `brief`, `instruction` | 실행 당시 `goal`, `accept`, `source`, 모듈 상대 경로 `files`와 `context`, 이번 추가 지시. 구버전·수동 확정에 없는 값은 추정하지 않는다 |
| `decisions` | 당시 적용된 결정 ID. 전역 `decisions`에서 ID와 대상 작업을 함께 대조한다. 현재 작업의 결정으로 과거 실행을 덮지 않는다. CLI 상세에는 `applied_decisions`도 제공한다 |
| `requested`, `observed` | 요청한 드라이버·별칭·모델·강도와 CLI가 보고한 모델·강도. 미보고 값은 미확인 |
| `resumed`, `handoff_from` | 이전 CLI 세션 재개 여부와 인계한 보고의 W 번호. 둘 다 있거나 인계만 있을 수 있다. 실제 세션 ID는 제공하지 않는다 |
| `queued_at`, `started`, `ended`, `duration_ms` | 시간대 포함 시각과 종료 후 소요 시간. 직접 CLI 실행에는 대기 시각이 없다. 실행 중에는 현재 시각과 시작 시각으로 경과 시간을 계산한다 |
| `events` | 최근 64개까지의 `{seq, kind, time}`. 실행 번호와 `seq` 조합으로 구분한다. 매 응답에서 해당 배열을 교체한다. 빈 배열이면 상태와 경과 시간만 표시한다 |
| `state`, `report`, `verification` | 최종 상태와 검증된 형식의 보고를 사용한다. 작업 완료와 코드 검증 결과는 별개다. `task.state`에는 파일·결정 변경이나 검증 실패도 반영된다 |

Codex의 `turn_started`, `turn_finished`, `turn_failed`, `message`와 `command`, `file_change`, `tool`, `search` 각각의 `_started`, `_finished`, `_failed`만 제공한다. `message`는 설명 이벤트가 있었다는 뜻이다. 명령 인수, 출력 원문, 내부 추론은 담지 않는다. 이벤트는 잠정 정보다. `turn_finished`가 있어도 최종 응답·세션·파일 검사에서 실패할 수 있다.

## C · 독립 리뷰와 통합 리뷰

자동 리뷰는 같은 기능 안에서 한 모듈의 구현 작업이 모두 완료되면 한 번 예약한다. 실행 슬롯 두 개를 공유하며 사용자가 요청한 작업을 먼저 배정한다. 같은 모듈은 겹쳐 실행하지 않는다. 두 모듈의 한 버전에는 최대 두 건의 자동 요청이 발생한다. 취소·실패한 자동 요청은 반복하지 않는다. 재시작 때 복구한 대기는 사용자가 재개해야 한다.

- `review_scope`는 `module`(모듈 한 개), `integration`(여러 모듈을 명시적으로 선택), `legacy`(예전 여러 모듈에 대한 단일 보고)다. `automatic`은 별도다. 모듈 목록은 `modules`를 쓰고 표시용 `module` 문자열을 분해하지 않는다.
- 작업에 연결할 때 값이 있으면 `feature`와 `review_tasks`를 모두 대조하고 `files`와 작업의 모듈 포함 경로가 겹치는지 확인한다. 이전 보고나 파일 직접 지정 리뷰에는 작업 ID가 없을 수 있다. 같은 R 번호를 여러 스레드에서 보여도 전체 건수는 한 번만 센다.
- `stale`은 현재 파일 버전이 다르거나 확인할 수 없는 경우다. `current`는 범위·기능·대상 작업·파일 조합별로 현 파일 버전에 해당하는 최신 실행이다. 진행 중이거나 실패한 실행도 최신일 수 있다. 수정 요청에는 `current && !stale && state === "done"`과 유효한 지적이 필요하다. 모듈과 통합 리뷰는 함께 유지된다.
- `report.summary`, `findings`, `uncertain`, `unverified`를 각각 보여 준다. 지적을 작업 파일별로 필터링할 때 `findings` 원본 인덱스를 보관한다. 수정 요청에는 `fix: {id: 리뷰번호, index: 원본인덱스}`를 전달한다.
- 사용자 확인 후 기존 `POST /api/action`에 `action: "review"`, 선택한 구현 작업의 `tasks`와 `stamps`, 고유 `nonce`를 보낸다. 선택 항목인 `files`는 `SignalRx/SignalRx.c`처럼 모듈명을 포함한다. 생략하면 선택한 작업의 대상·참고 파일 전부를 사용한다. 실제 포함된 모듈이 두 개 이상일 때만 통합 리뷰가 된다.

## 후속 화면 작업

기준 UI는 `aa056c2`다. 이후 UI 변경은 별도 브랜치에서 진행한다. `ui/common.jsx`의 최신 리뷰 선택은 서버의 `current`를 우선하고 이전 응답은 기존 방식으로 처리한다. `ui/turn.jsx`는 보류 이유를 제목으로 쓰고 `ui/thread.jsx`는 리뷰 범위와 이전 버전, 미검증 항목을 표시한다. 엔진은 코디네이터별 사양과 지침, 모델별 동시 실행 제한과 사용자 우선 순서를 함께 적용한다.
