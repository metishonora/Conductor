# Phase 3.0 · 사양 분석과 담당자 질의

분석 결과는 작업 폴더의 `studies/S….md`에서 읽는다. 같은 이름의 JSON은 후속 작업이 참조할 원본이다. 사양 수정을 반영할 때는 새로 분석한다. 이전 원문 인용과 해석은 기록에 남는다.

## 먼저 로컬에서 확인하기

```sh
python -BS tests/phase30.py
python conductor.py study --sample
python conductor.py -w demo-study study --questions Q001 Q003
python conductor.py -w demo-study serve
```

첫 명령은 임시 폴더에서 S1~S4를 확인한다. 두 번째 명령은 비어 있는 `demo-study`에 합성 판독본 두 개를 넣는다. 이미 만들었다면 `python conductor.py -w demo-study study`로 다시 연다. 세 번째 명령은 선택한 질의와 인용만 출력한다. 외부 전송은 없다. 화면에서는 Beacon 코디네이터에 “LightCtrl 입출력과 역할” 또는 “사양 질의”를 물어볼 수 있다. 전용 분석 화면은 별도 UI 작업이다.

## 실제 자료의 로컬 판독

1. `python conductor.py -w workspace init Project --zsh`로 비어 있는 실사용 폴더를 준비한다. 기존 폴더라면 생략한다.
2. `workspace/specs`에 예를 들어 `Beacon 2.0.pdf`와 선택 사항인 `Beacon 1.0.pdf`를 넣는다. 현재 문서 이름과 버전을 확인한다. 등록한 버전 중 가장 가까운 이전 버전이 비교 대상이다.
3. 기존 설정의 `[spec] tool`에 설치된 `pdfcraft-cli` 실행 파일을 지정한다. 같은 이름의 UTF-8 텍스트 또는 Markdown 판독본이 있으면 그쪽을 우선한다. 쪽 구분은 폼피드(U+000C), 삭제한 문구는 `~~취소선~~`을 쓴다. 텍스트 판독으로 그림 차이를 검증할 수 없다.
4. `python conductor.py -w workspace study --register Beacon 2.0`을 실행한다. 이미 코디네이터와 공통 버전을 선택했다면 `study --area A01`처럼 번호를 쓴다. 분석 번호로 과거 결과를 열려면 `study --show S…`를 쓴다. `--json`으로 구조화된 결과를 볼 수 있다.

기본값은 로컬 판독이다. `SW-C SignalRx`, `1. 공통` 같은 제목과 식별자, 역할·입력·출력·상태·요구사항 표를 사용한다. [합성 판독본](examples/study/text)과 [PDF 두 버전](examples/study/pdf)을 참고한다. 서술형·다단 편집·그림만 있는 쪽은 판독이 불완전할 수 있다. 미분류, 취소선 판독 불확실, 빈 쪽, 그림 비교 미실시를 따로 검토한다. 이전 판이 없으면 **비교 불가**다. 그림 변화는 원문 확인이 필요한 후보로만 다룬다.

## 명시적 모델 분석

사내 경유, 승인, 모델 설정을 직접 확인한 뒤에만 실사용 폴더에서 다음 명령을 쓴다. 이전·현재 두 문서의 판독된 줄과 분석 지침이 선택한 CLI로 전달된다. 다른 업무 폴더와 기존 구현 대화는 분석 입력에서 제외한다.

```sh
python conductor.py -w workspace --live study --area A01
python conductor.py -w workspace --live study --area A01 --model sonnet --effort high
```

`analysis` 역할의 설정을 사용한다. 모델과 강도는 이번 요청만 바꿀 수 있다. 동일 자료·설정·지침은 저장한 분석을 재사용한다. 판독 결과의 근거 위치와 원문은 프로그램이 채운다. 모델이 제시한 요약, 분류, 질의와 영향 범위는 사용자가 검토한다. 등록하지 않은 모델, 없는 근거 줄, 삭제된 문구, 공급자가 보고한 모델 불일치, 입력 512 KiB 초과 시 중단한다. 자동 분할·재시도·다른 제공자로의 전환은 없다.

## 화면 연동

기존 루프백 인증과 Origin 검사를 사용한다. `GET /api/state`의 `studies[area]`에는 최근 분석의 `id, from, to, mode, counts, stale, created`만 있다. `POST /api/study`는 로컬 판독과 조회만 지원한다.

| 요청 본문 | 응답 |
| --- | --- |
| `{"op":"read","area":"A01"}` | 로컬 판독 및 저장. 같은 입력은 캐시 재사용 |
| `{"op":"get","area":"A01","id":"S…"}` | 분석 결과와 원본 변경 여부. id를 생략하면 최근 결과 |
| `{"op":"questions","area":"A01","id":"S…","questions":["Q001"]}` | 선택한 질의의 Markdown. 이전 판독이면 중단 |

- `requirements[].evidence[]`의 버전·쪽·행·인용을 함께 표시한다. `numbered=false`는 내부 추적용 식별자다. `summary`는 모델의 해석이다. `texts`는 유효 문구이고 `changes[].before/after`에는 삭제된 근거도 있다.
- `interfaces`는 이름이 같은 단일 송신 출력과 수신 입력을 연결한다. `modules[].changes`는 직접 변경과 관련 인터페이스 변경을 포함한다. 이름이 다른 포트나 중간 매핑의 실제 의미까지 추정하지 않는다.
- `questions[].required`는 구현 전 필수 여부, `modules`는 예상 범위, `uncertain`은 연결 확인 필요 여부다. `unassigned`, `blank`, `unsure`는 각각 이전·현재 순서다. `drawings.unchecked`는 비교하지 못한 현재 쪽이다.
- 변경된 사양은 새 분석으로 확인한다. 과거 분석 번호로 읽는 원문은 당시 판독본 인용이다. `/api/page`는 현재 파일만 그리므로 과거 분석이 stale이면 해당 그림을 과거 원본처럼 사용하지 않는다.

## 재현 기준

[시험 기준](tests/phase30.py)은 모듈·쪽·변경 유형·영향 범위와 네 질의를 고정한다. [실제 PDF 점검](tests/phase30_pdf.py)은 `python -BS tests/phase30_pdf.py --tool /path/to/pdfcraft-cli`로 실행한다. `--reference`는 개발 환경에서만 사용하는 대체 판독 시험이며 pdfplumber와 pypdfium2가 필요하다. 두 방법 모두 합성 파일만 읽는다. PDF 생성기를 다시 실행하려면 ReportLab이 설치된 개발 환경에서 `python tools/make_study.py`를 사용한다.
