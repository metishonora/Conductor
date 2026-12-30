# Phase 2.3.1 · Zsh에서 사내 CLI 연결하기

## 1. 처음에는 진단만 실행

평소 세 CLI를 쓰는 **Zsh**에서 Git 저장소 루트로 이동합니다.

```sh
python conductor.py doctor
```

별도 작업 공간이 필요 없습니다. Zsh 초기화 파일을 읽고 별칭·함수로 각 CLI의 도움말만 호출합니다. Conductor가 프롬프트를 모델에 전송하거나 인증 설정을 바꾸지 않습니다. 초기화 파일과 래퍼 자체는 평소처럼 실행되므로 신뢰하는 환경에서 사용하세요.

| 결과 | 확인한 내용 | 실패하면 |
| --- | --- | --- |
| D0 | Zsh 탐색, 빈 인수, 한글·JSON 인수와 표준 입력 | Zsh 실행 경로, `.zshenv`·`.zshrc` 종료 상태와 인코딩 확인 |
| D1 | `codex exec`의 모델, 강도, JSON, 읽기 전용 독립 리뷰 옵션 | 사용 중인 별칭과 `codex exec --help` 확인 |
| D2 | `codex exec resume` 전용 옵션 | `codex exec resume --help` 확인 |
| D3 | Claude Code의 비대화형 실행, 도구 제한, 세션 재개 옵션 | `claude --help` 확인 |
| D4 | Antigravity의 `stream-json` 입출력과 `--conversation` 등 | 선택 항목. 활성화 전까지 Codex와 Claude 시험 가능 |
| D5 | `-w`로 지정한 작업 공간의 모델 ID 형식과 강도 조합 | 로컬 `config.toml`과 저장한 역할 설정 확인 |

**DOCTOR OK**는 필수 항목을 통과했다는 뜻입니다. `effort config`는 실행마다 `-c` 또는 `--config`로 강도를 넘긴다는 뜻입니다. 사내 경유·인증·모델 사용 가능 여부는 실제 환경에서 별도로 확인합니다.

**결과를 공유할 때는 D 번호와 O/X, 실패 코드 또는 누락된 옵션 이름만** 전달하세요. 초기화 파일, 경로, 서버 주소, 인증 정보, 세션 ID와 업무 자료는 PC 안에 보관합니다.

### D0에서 멈추는 경우

`44522a1`에서 `D0 X · OUTPUT`을 보았다면 `phase-2.3.1` 작업 폴더에서 다음 명령으로 업데이트하고 재시도하세요. 사용자 초기화 파일을 변경할 필요는 없습니다.

```sh
git pull --ff-only
git rev-parse --short HEAD
python conductor.py doctor
```

`D0 X`가 나오면 D1~D4를 실행하지 않습니다. 예를 들어 `D0 X · ZSHRC`까지 알려 주세요. `EXIT`라면 숫자도 포함합니다. 원인을 확인할 때까지 초기화 파일 수정이나 `--live` 실행은 보류하세요.

| 코드 | 확인 지점 |
| --- | --- |
| `START`, `BRIDGE`, `LOCAL` | Zsh 프로세스 시작, Git의 브리지 파일 또는 임시 폴더 |
| `HOME`, `CWD` | 초기화 파일 디렉터리 또는 작업 폴더 복원 |
| `ZSHENV`, `ZSHRC` | 해당 초기화 파일의 종료 상태. 터미널이 있을 때만 성공하는 마지막 조건문도 확인 |
| `ARGV`, `EMPTY`, `JSON`, `UTF8` | 인수의 개수·형식, 빈 값, 따옴표·공백 또는 한글 |
| `STDIN`, `NO_OUTPUT` | 표준 입력을 읽지 못했거나 응답 없이 종료 |
| `FRAME_START`, `FRAME_END`, `FRAME_ORDER` | 응답 경계의 누락·중복 또는 순서 오류 |
| `OUTPUT_HEAD`, `OUTPUT_TAIL` | 분리한 진단 결과의 첫 줄 또는 마지막 줄 불일치 |
| `TIMEOUT`, `EXIT` | 점검 시간 초과 또는 Zsh가 중도 종료한 코드 |

## 2. 별도 시험 폴더 만들기

```sh
python conductor.py -w trial-zsh init Trial --sample --zsh
```

최초 한 번만 실행합니다. 예시 모듈 두 개가 생깁니다. 기존 작업 폴더를 덮어쓰지 않습니다. 예시 경로 `trial-zsh/`는 Git에서 제외됩니다.

`trial-zsh/config.toml`만 편집합니다.

1. `[cli]`의 `launcher = 'zsh'`를 유지합니다. `codex`, `claude`, `antigravity`, `node` 실행 경로는 비워 둡니다. Zsh를 찾지 못할 때만 `zsh`에 실제 `zsh.exe`의 Windows 절대 경로를 작은따옴표로 적습니다.
2. `[models.sol]`과 `[models.sonnet]`에 승인된 실제 `id`와 지원하는 `efforts`를 입력합니다. 예시 기본값은 Sol에 low·medium·high, Sonnet에 medium·high를 사용합니다. 지원 범위가 다르면 `[defaults]`와 `[roles.*]`도 함께 조정합니다.
3. 첫 시험은 `antigravity_verified = false`로 둡니다. `approved = false` 상태에서도 다음 진단을 할 수 있습니다.

```sh
python conductor.py -w trial-zsh doctor
```

`실행 잠김`은 승인을 켜기 전 정상입니다. 승인된 사내 경로와 데이터 처리 범위를 직접 확인한 경우에만 로컬 설정의 `approved`를 `true`로 바꿉니다. API 키나 토큰은 설정에 넣지 않습니다.

## 3. 실제 CLI로 합성 작업만 시험

```sh
python conductor.py -w trial-zsh --live serve
```

브라우저에서 실제 호출이 발생하며 사용량이 차감될 수 있습니다. 새 시험 폴더에서 “진행 상황 알려줘”를 보내고 Claude의 응답을 확인합니다. 이어서 “SignalRx와 LightCtrl 경계값 점검 작업을 등록해줘”를 보내 제안을 확인한 뒤 등록합니다. 별도 실행 버튼을 눌러야 두 작업이 시작됩니다. [L2~L5 확인표](VALIDATION.md#사내-cli-연동-확인)에 따라 중지·재개, 독립 리뷰, 재시작을 확인합니다. `python start.py`는 계속 모의 모드로 열립니다.

## 실행 방식과 제한

- `--zsh`는 새 작업 폴더에서만 선택합니다. 기존 설정에서 `launcher`가 없으면 직접 실행을 유지합니다. Zsh 방식에서 별칭·함수가 없으면 중단합니다. 시스템의 같은 이름 실행 파일로 자동 전환하지 않습니다.
- 새 Zsh 프로세스가 사용자 `.zshenv`와 `.zshrc`를 순서대로 읽습니다. 시작 출력과 입력을 분리하고 작업 폴더를 복원합니다. 로그인 전용 파일, 현재 터미널에서만 임시로 정의한 별칭, TTY 전용 설정은 재현되지 않을 수 있습니다.
- Conductor는 진단, 도움말과 자동 실행에서 셸이 응답 앞뒤에 추가한 터미널 문구를 분리합니다. CLI나 래퍼가 응답 안에 출력한 문구는 그대로 검증합니다. 응답 경계가 불분명하면 작업 결과를 채택하지 않습니다.
- Zsh 방식의 작업과 코디네이터 대화는 모델 요청 전에 해당 CLI의 도움말을 다시 검사합니다. 초기화나 도움말 명령 하나가 12초를 넘으면 점검을 중단합니다. 진단 결과에 도움말 원문이나 래퍼 정의를 넣지 않습니다.
- `--output-schema` 또는 `--json-schema`만 지원하지 않는 경우 로컬 설정에서 `output_schema = false`를 선택하고 `-w trial-zsh doctor`를 다시 실행합니다. JSON 응답과 세션 ID 검증은 유지됩니다.
- Antigravity는 `agy` 함수의 사내 경유와 스트림 응답, 명시적 세션 재개를 확인한 뒤에만 활성화합니다. [모델·강도와 Antigravity 설정](GUIDE.md#모델과-추론-강도)을 참고하세요.
