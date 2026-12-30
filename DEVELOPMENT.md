# 개발과 재현

[Phase 2.2 구현 근거와 Claude 리뷰 안내](IMPLEMENTATION_RATIONALE.md)

제품 실행에는 Python 3.9 이상과 브라우저가 필요합니다. 런타임은 표준 라이브러리와 동봉한 TOML 파서로 구성됩니다. UI 소스 변경 및 브라우저 자동 검증에만 저장소 루트의 Node.js 환경을 사용합니다. 배포 ZIP에는 개발용 Node.js 의존성이나 테스트용 CLI가 필요 없습니다.

## 구성

| 위치 | 담당 |
| --- | --- |
| `engine/server.py` | 127.0.0.1 전용 HTTP 처리, Host·Origin·제어 토큰, 상태 변경 감지 |
| `engine/desk.py` / `tickets.py` | 기록 잠금 안에서 요청 검증, 중복 처리, 대기열 관리, 재시작 보류 |
| `engine/coordinator.py` / `planning.py` | 선택 범위의 대화 입력 및 허용한 제안만 검증 |
| `engine/runner.py` / `staging.py` | 세션 연결, 작업 사본 준비, 변경 확인·적용, 독립 리뷰 |
| `engine/drafts.py` / `publication.py` | 명시적 비교·적용·폐기, 전후 해시 및 중단 복구 |
| `engine/agents.py` / `process.py` | CLI 실행과 종료, 출력 계약 검증, 실패 분류 |
| `engine/records.py` / `dashboard.py` | 작업 공간 기록과 읽기 전용 HTML 내보내기 |
| `ui` / `assets/app.html` | React 화면 소스와 빌드 결과. HTML 본문에 로컬 글꼴과 초기 데이터를 주입 |
| `engine/guides.py` / `templates/guides` | 역할별 지침의 기본값, 저장, 실행에 전달할 내용. 고정 규칙은 `templates/AGENTS.md`와 `engine/coordinator.py` |
| `ui/board.jsx` / `roles.jsx` | 코디네이터에 매달린 스레드 지도, 역할별 모델과 지침 편집 |
| `ui/coordinator.jsx` / `thread.jsx` / `turn.jsx` | 코디네이터 대화, 작업 한 건, 사용자가 답할 한 건. `common.jsx`의 `turns()`가 답할 일의 종류와 순서를 정함 |
| `tools/package.py` | 새 시험용 작업 폴더에서 미리보기 생성, 허용 목록으로 배포, 압축 해제 검사 |

## 실행

저장소 루트에서 실행합니다. 개발 의존성은 `npm ci`로 설치합니다. Node 의존성은 저장소 루트의 `package-lock.json`을 기준으로 합니다. Playwright가 사용할 Chromium 또는 Chrome이 필요합니다. 네트워크를 허용할 필요 없이 준비된 의존성으로 실행할 수 있습니다.

```sh
node ui/build.mjs
python3 -BS -m unittest discover -s tests -v
python3 -BS tests/loopback.py
python3 -BS check.py
node tests/ui.mjs
node tests/dashboard.mjs
python3 -BS tools/package.py
CONDUCTOR_HTML=Conductor.html node tests/dashboard.mjs
python3 -BS tests/release.py
```

선택 시험 `python3 -BS tests/upgrade.py`는 이 폴더와 형제 폴더 `../Phase2.1/`의 전체판 ZIP을 각각 임시로 풀어 합성 기록의 호환성을 확인합니다. 실제 작업 폴더를 변경하지 않습니다.

Node가 없으면 Python 테스트 중 대체 CLI 시험은 건너뜁니다. 브라우저 시험은 각자 일회성 폴더를 만들고 종료 시 정리합니다. `tests/ui.mjs`는 임시 127.0.0.1 포트를 사용합니다. `tests/dashboard.mjs`는 네트워크 차단 상태에서 읽기 전용 파일을 엽니다.


## 배포 경계

실행용 전체 ZIP, 두 파일로 된 정적 미리보기 ZIP, 독립 코드 리뷰 지침 ZIP을 따로 만듭니다. 매번 새로 만든 예시의 시각과 실행 기록이 포함되어 전체 ZIP의 체크섬이 달라질 수 있습니다. 배포 시 해당 빌드의 체크섬을 사용합니다. `tests/release.py`는 실제 ZIP을 한글 경로에 풀어 시작 파일과 대화형 브라우저, 2파일 미리보기를 다시 확인합니다. 기존 Phase2, Phase2_review와 Phase2.1, 로컬 작업 공간, 실제 설정, 로그, 테스트 출력은 배포 목록에 넣지 않습니다.
