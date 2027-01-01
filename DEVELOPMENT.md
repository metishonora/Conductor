# 개발과 재현

[구현 근거](IMPLEMENTATION_RATIONALE.md) · [작업과 리뷰](PHASE24.md) · [사양 분석](PHASE30.md) · [질의와 인계](PHASE31.md)

제품 실행에는 Python 3.9 이상과 브라우저가 필요합니다. 런타임은 표준 라이브러리와 동봉한 TOML 파서로 구성됩니다. UI 소스 변경과 브라우저 및 대체 CLI 시험에는 Node.js를 사용합니다. Zsh 시험에는 Zsh 5.9를 사용했습니다.

## 구성

| 위치 | 담당 |
| --- | --- |
| `engine/server.py` | 127.0.0.1 전용 HTTP 처리, Host·Origin·제어 토큰, 상태 변경 감지 |
| `engine/desk.py` / `tickets.py` | 기록 잠금 안에서 요청 검증, 중복 처리, 대기열 관리, 재시작 보류 |
| `engine/coordinator.py` / `planning.py` | 선택 범위의 대화 입력 및 허용한 제안만 검증 |
| `engine/runner.py` / `staging.py` | 세션 연결, 작업 사본 준비, 변경 확인·적용, 독립 리뷰 |
| `engine/drafts.py` / `publication.py` | 명시적 비교·적용·폐기, 전후 해시 및 중단 복구 |
| `engine/agents.py` / `process.py` | CLI 실행과 종료, 출력 계약 검증, 실패 분류 |
| `engine/progress.py` | 허용된 Codex 이벤트만 실행별로 기록하고 조회 시 재검사 |
| `engine/reviews.py` | 모듈별 완료 조건, 파일 버전, 중복 방지, 수정 지적의 유효성 |
| `engine/launch.py` / `engine/zsh_bridge.zsh` / `engine/doctor.py` | Zsh 시작, 명령별 옵션 선택과 노출 정보를 제한한 진단 |
| `engine/records.py` / `dashboard.py` | 작업 공간 기록과 읽기 전용 HTML 내보내기 |
| `ui` / `assets/app.html` | React 화면 소스와 빌드 결과. HTML 본문에 로컬 글꼴과 초기 데이터를 주입 |
| `engine/guides.py` / `templates/guides` | 역할별 지침의 기본값, 저장, 실행에 전달할 내용. 고정 규칙은 `templates/AGENTS.md`와 `engine/coordinator.py` |
| `engine/editor.py` | 화면에서 누른 파일을 편집기로 열기, 저장소의 원본 찾기 |
| `engine/pdf.py` | pdfcraft-cli 실행, 글자 위를 지나는 취소선 찾기, 그림 비교. 판정을 바꾸면 `specs.FORMAT`을 올림 |
| `engine/specs.py` / `ui/changes.jsx` | 사양 두 버전의 비교, 변경별 담당 스레드와 제외 표시. 비교 방식을 바꾸면 `FORMAT`을 올림. PDF 판독본은 `specs/.cache/*.pages.json`에 두고 비교와 분석이 함께 씀 |
| `engine/coverage.py` / `ui/modules.jsx` / `answers.jsx` | 바뀐 구간과 요구사항을 이어 모듈별로 남은 일을 한 번씩만 셈. 모듈 배정, 질문 답변과 변경, 요구사항 기록 화면 |
| `engine/links.py` / `templates/connect.toml` / `CONNECT.md` | 사내 자료 위치의 경로 모양, 사내 AI가 읽을 안내, `connect` 점검과 코드 |
| `engine/verify.py` / `ui/verify.jsx` | TC, 빌드, SIL, T32. 대기열 없이 기록(`verify.records`)에서 다음 단계를 정함(`step`). 실행 결과는 실행 기록의 `auto`에 남고 `records.verdict`가 읽음 |
| `engine/adapter.py` / `templates/adapter.py` / `examples/connect` | 사내 스크립트 실행기, 사내 AI가 복사할 예시, 연습용 연결 |
| `engine/sources.py` | DB, 지침, 예시를 글자 파일로 바꿔 작업 사본 옆 `_reference`에 놓기 |
| `engine/areas.py` | 사양 문서별 코디네이터, 모듈 소유, 프로젝트 공통 사양 버전. 기록에서는 `areas`와 기능의 `area`, `release` |
| `engine/study.py` / `requirements.py` / `analyst.py` | 사양 판독본과 근거, 버전 비교, 필수·참고 질의, 명시적 분석 모델 호출 |
| `engine/basis.py` / `traceability.py` / `trace_cli.py` | 모듈별 근거와 확정 답변 연결, 적용 전 조건 확인, 요구사항별 실행 이력, CLI |
| `ui/board.jsx` / `roles.jsx` | 코디네이터에 매달린 스레드 지도, 역할별 모델과 지침 편집 |
| `ui/coordinator.jsx` / `thread.jsx` / `turn.jsx` | 코디네이터 대화, 작업 한 건, 사용자가 답할 한 건. `common.jsx`의 `turns()`가 답할 일의 종류와 순서를 정함 |
| `tools/package.py` | 새 시험용 작업 폴더에서 미리보기 생성, 허용 목록으로 배포, 압축 해제 검사 |

## 실행

저장소 루트에서 실행합니다. 개발 의존성은 `npm ci`로 설치합니다. Node 의존성은 저장소 루트의 `package-lock.json`을 기준으로 합니다. Playwright가 사용할 Chromium 또는 Chrome이 필요합니다. 네트워크를 허용할 필요 없이 준비된 의존성으로 실행할 수 있습니다.

```sh
node ui/build.mjs
python3 -BS -m unittest discover -s tests -v
python3 -BS tests/loopback.py
python3 -BS tests/phase24.py --samples
python3 -BS tests/phase31.py --all
python3 -BS check.py
node tests/ui.mjs
node tests/dashboard.mjs
node tests/trace.mjs
node tests/spec.mjs
node tests/verify.mjs
python3 -BS -m unittest discover -s tests -p test_zsh.py -v
```

`tests/test_zsh.py`는 임시 홈과 Zsh 시작 파일을 만들어 합성 실행기만 호출합니다. Zsh나 Node가 없으면 해당 시험은 건너뜁니다. `tests/ui.mjs`는 임시 127.0.0.1 포트에서 동작하고 `tests/dashboard.mjs`는 네트워크를 차단한 채 미리보기를 엽니다.

## 브랜치

- `main`은 엔진, CLI 연결, 문서를 포함한 기준 브랜치입니다.
- `conversation-first-ui`는 화면 전용 작업 브랜치입니다. 화면에 필요한 엔진 변경은 여기서 함께 고칩니다.
- `phase-2.4`에는 `conversation-first-ui`의 `aa056c2`까지 병합했습니다. 후속 UI 커밋은 자동으로 반영되지 않습니다.
- `phase-3.0`은 2.4 안정화까지 포함합니다. `phase-3.1`은 3.0에서 이어집니다. 이후 UI를 반영할 때 `ui/turn.jsx`의 답변 식별자·대상 재확인, `ui/common.jsx`의 공유 질의 집계와 원본 변경 차단을 유지하세요.
- `Conductor.html`과 `assets/app.html`은 생성 파일입니다. 충돌하면 손으로 풀지 말고 다시 만듭니다.

## Git 전달

현재 전달 단위는 Git 브랜치입니다. 실제 설정, 작업 폴더, 대화, 세션, 로그, 시험 출력은 커밋하지 않습니다. 기존 `tools/package.py`와 압축 파일을 쓰는 이전 시험은 2.4 전달 절차에서 제외합니다.
