# Commission Manager

창작 커미션을 신청하고, 작가(관리자)가 수락·거절·완료 처리하는 웹서비스입니다.
신청자는 자신의 신청만 조회·수정·취소할 수 있습니다.

## 기술 및 구성

Python 3.10 이상, FastAPI, SQLite, PyJWT, HTML/CSS/JavaScript, unittest.
프론트엔드는 API와 동일한 서버에서 제공됩니다. 별도의 Node.js 빌드는 필요하지 않습니다.

## 로컬 실행 (Windows PowerShell)

프로젝트 폴더를 VS Code에서 열고 터미널에서 실행합니다.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:JWT_SECRET = (& .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))").Trim()
.\.venv\Scripts\python.exe seed.py admin --role admin
.\.venv\Scripts\python.exe -m uvicorn app:create_app --factory --host 127.0.0.1 --port 8000
```

관리자 비밀번호는 seed.py 실행 중 직접 입력합니다. 8자 이상이어야 합니다.
일반 계정은 브라우저에서 회원가입하거나 같은 방식으로 `seed.py demo --role user`를 실행해 생성합니다.
접속: http://127.0.0.1:8000
API 문서: http://127.0.0.1:8000/docs

DB는 최초 시작 또는 seed.py 실행 시 자동 생성됩니다. 기본 위치: data/commission.db.
DB를 지우지 않으면 서버 재시작 후에도 신청이 유지됩니다.
JWT_SECRET을 새로 생성하면 기존 로그인 토큰은 무효화됩니다.

## Linux / JCloud 실행

JCloud 인스턴스의 OS 및 수업 환경에 맞춰 먼저 Python 3.10 이상, pip, venv, git을 준비합니다.
GitHub 저장소를 clone한 다음 프로젝트 폴더에서 실행합니다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export JWT_SECRET="$(.venv/bin/python -c 'import secrets;print(secrets.token_hex(32))')"
.venv/bin/python seed.py admin --role admin
.venv/bin/python seed.py demo --role user
.venv/bin/python -m uvicorn app:create_app --factory --host 0.0.0.0 --port 8000
```

JCloud 방화벽/보안그룹에서 TCP 8000 인바운드 접근을 허용하고 외부 PC에서
`http://<JCloud-공인-IP>:8000`에 접속합니다. 포트 및 네트워크 정책은 실제 JCloud 설정에 맞춥니다.
채점 기간에는 프로세스를 유지해야 합니다. 예를 들어 동일 터미널의 환경변수를 설정한 상태로
`nohup .venv/bin/python -m uvicorn app:create_app --factory --host 0.0.0.0 --port 8000 > server.log 2>&1 &`
를 사용할 수 있습니다. 서버 재시작에 대비해서 비밀키는 서버에만 안전하게 보관하고 같은 값으로 다시 실행합니다.
공개 서비스 운영 시 HTTPS 적용 및 로그인 시도 제한이 필요하나, 본 과제에서는 구현하지 않습니다.
테스트 계정 비밀번호는 GitHub가 아닌 LMS에만 제출하세요.

## 환경변수

| 이름 | 설명 |
|---|---|
| JWT_SECRET | 인증 서명용 32자 이상 무작위 비밀 문자열 (필수) |
| DB_PATH | SQLite 파일 경로 (선택. 기본값 data/commission.db) |

## 핵심 업무 규칙

- 유형: 포스터 7,000원 / 배경화면 10,000원 / 도트 15,000원. 가격은 서버가 결정.
- 동일 사용자는 동일 유형의 활성 신청(대기/진행 중)을 한 개만 보유할 수 있습니다.
- 본인만 대기 중인 신청 내용을 수정하거나 취소합니다.
- 관리자는 대기 중 신청을 수락 또는 거절하고, 수락한 건만 완료 처리합니다.
- 취소·거절·완료 건은 더 이상 수정·상태 전이가 불가능합니다.
- 삭제 대신 취소로 처리해 신청 및 처리 이력을 보존합니다.
- 상태 변경과 이력 INSERT는 SQLite 트랜잭션으로 원자적으로 처리합니다.
- 일반 계정은 회원가입 시 서버가 user 역할을 강제합니다. 관리자 계정은 CLI로만 생성합니다.

## 상태 흐름

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> accepted: 관리자 수락
    pending --> rejected: 관리자 거절
    pending --> cancelled: 본인 취소
    accepted --> completed: 관리자 완료
```

## API

| Method | Path | 기능 |
|---|---|---|
| POST | /api/register | 일반 회원가입 |
| POST | /api/login | JWT 발급 |
| GET | /api/me | 현재 계정 조회 |
| GET | /api/requests | 신청 목록 |
| POST | /api/requests | 신청 등록 |
| GET | /api/requests/{id} | 상세 및 처리 이력 |
| PUT | /api/requests/{id} | 대기 신청 내용 수정 |
| POST | /api/requests/{id}/transition | accept/reject/complete/cancel |
| GET | /api/health | 서버 상태 |

## 자동화 테스트

```bash
python -m unittest discover -s tests -v
```

Windows에서 가상환경 사용 시:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

각 테스트는 임시 DB와 별도 계정을 사용하므로 실제 데이터에는 영향이 없습니다.
정상 처리, 권한 위반, 잘못된 입력, 중복 신청, 잘못된 상태 변경, DB 재접속 시 지속성,
이력 저장 실패 시 상태 롤백, 비밀번호 해시 및 역할 강제를 검증합니다.

## 제한사항 및 AI 활용

실제 결제, 파일 업로드, 알림 기능, 비밀번호 복구, HTTPS 자체 구성은 포함하지 않습니다.
과제 요구사항에 맞춰 신청부터 완료까지의 흐름을 우선 구현했습니다.
ChatGPT를 활용해 설계 초안, 서버·UI 코드 및 테스트를 작성했습니다.
자동화 테스트 8개 통과 결과는 docs/test-results.txt를 참고하세요. 개발 환경의 Chromium 실행 파일 부재로 실제 브라우저 클릭 테스트는 완료하지 못했습니다. 로컬 화면 검증, JCloud 배포, 보고서 작성 및 시연은 별도로 진행하고 실제 결과를 기록해야 합니다.
