<p align="center">
  <img alt="FastAPI Agent Blueprint 로고" src="assets/logo.png" width="170">
</p>

<h1 align="center">FastAPI Agent Blueprint</h1>

<p align="center">
  <b>사람과 AI 코딩 에이전트가 함께 키워 가는 FastAPI 백엔드.</b><br>
  API, 백그라운드 워커, 관리자 화면이 같은 비즈니스 로직을 씁니다.<br>
  프로젝트 규칙은 저장소에 적혀 있고, 핵심 규칙은 CI가 검사합니다.
</p>

<p align="center">
  <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint/actions/workflows/ci.yml"><img src="https://github.com/Mr-DooSun/fastapi-agent-blueprint/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.12.9%20to%203.14-blue.svg" alt="Python 3.12.9 to 3.14"></a>
  <a href="../LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="MIT License"></a>
  <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint"><img src="https://img.shields.io/github/stars/Mr-DooSun/fastapi-agent-blueprint?style=social" alt="GitHub stars"></a>
</p>

<p align="center">
  <a href="#빠르게-실행하기"><b>빠르게 실행하기</b></a>
  · <a href="#비교">나에게 맞을까?</a>
  · <a href="#기여하기">기여하기</a>
  · <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint/generate">템플릿으로 시작하기</a>
  · <a href="../README.md">English</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/admin-dashboard-dark.png">
    <img alt="두 데모를 실행한 뒤의 관리자 대시보드. 데이터 개수, 날짜별 새 데이터, 인프라 상태가 보인다" src="assets/admin-dashboard-light.png" width="820">
  </picture>
</p>

<p align="center"><em>빠른 실행과 두 데모를 마친 뒤의 기본 관리자 화면. SQLite와 인메모리 서비스로 동작하며 API 키가 없습니다.</em></p>

## 무엇이 들어 있나

- **비즈니스 로직은 한곳에.** 도메인마다 폴더가 하나씩 있고, 그 안의 서비스를 HTTP API,
  Taskiq 백그라운드 작업, NiceGUI 관리자 화면이 함께 씁니다.
- **인프라 없이 로컬에서 시작.** 처음에는 SQLite, 인메모리 서비스, 가짜(stub) AI 모델로
  실행됩니다. PostgreSQL, MySQL, S3, SQS, 실제 모델은 필요할 때 연결하세요.
- **바로 이어 만들 수 있는 AI 기능.** 출처를 함께 보여 주는 재사용 가능한 RAG 파이프라인,
  멀티 에이전트 예제, AI 호출 사용량 기록, 선택해서 켜는 MCP 서버가 있습니다.
- **코딩 에이전트가 따를 수 있는 규칙.** Claude Code와 Codex용 공통 지침과 작업별 스킬 17개,
  Antigravity 설정이 있습니다. AI 도구 없이도 개발할 수 있습니다.

<a id="60초-만에-실행"></a>

## 빠르게 실행하기

Python **3.12.9~3.14**, [uv](https://docs.astral.sh/uv/), Git, `make`, `curl`이 필요합니다.
데모를 실행하려면 PATH에 `python3`도 있어야 합니다.
Docker, 클라우드 계정, API 키는 필요 없습니다.

**터미널 1: 백엔드 실행**

```bash
git clone https://github.com/Mr-DooSun/fastapi-agent-blueprint.git
cd fastapi-agent-blueprint
make quickstart
```

**터미널 2: 같은 폴더에서 데모 실행**

```bash
make demo       # 회원가입, 토큰, 사용자 생성·수정·삭제
make demo-rag   # 문서를 올리고 질문해서 출처가 달린 답변 받기
```

이제 열어 보세요.

- **API 문서:** <http://127.0.0.1:8001/docs>
- **관리자 화면:** <http://127.0.0.1:8001/admin>. `make demo`를 실행한 뒤에는
  `demoadmin` / `demoadmin123`으로 로그인합니다. 새 데이터베이스에서 `admin` / `admin`을
  쓰면 첫 관리자를 만드는 화면이 열립니다.

> [!NOTE]
> 기본 Python이 3.15라면 `UV_PYTHON=3.14 make quickstart`로 실행하세요. 관리자 화면은
> 아직 3.15에 설치되지 않습니다([#553](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues/553)).

이 계정과 설정은 로컬 체험용입니다. 체험은 새로 클론한 폴더에서 하세요. 기존 개발 환경에서
`make quickstart`를 실행하면 선택 패키지가 제거될 수 있습니다.
다음 단계: [빠른 실행 상세](quickstart.md) ·
[전체 시연](canonical-demo.md) ·
[개발 환경 설정](reference.md#local-development-with-postgresql).

## 실행 화면

<table>
<tr>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/admin-agents-dark.png">
    <img alt="에이전트 화면. research_assistant 워크플로가 classify, retrieve, summarise, answer 순서로 그려져 있고 샘플 실행 버튼이 있다" src="assets/admin-agents-light.png" width="100%">
  </picture>
</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/admin-docs-query-dark.png">
    <img alt="문서 질의 화면. 질문과 문서 세 개로 만든 답변, 출처가 보인다" src="assets/admin-docs-query-light.png" width="100%">
  </picture>
</td>
</tr>
<tr>
<td><b>에이전트.</b> 코드로 정의한 워크플로를 보고 샘플을 실행합니다. 그림을 보려면 <code>pydantic-ai</code> extra가 필요합니다.</td>
<td><b>문서 질의응답.</b> 기본 stub은 모델을 호출하지 않고 검색과 출처 표시를 보여 줍니다.</td>
</tr>
</table>

<details>
<summary>터미널에서 API 데모 보기 (GIF, 0.9 MB)</summary>

![터미널 녹화: 회원가입, 관리자 로그인, 사용자 생성과 목록 조회](assets/cast/demo.gif)

</details>

## 백엔드 기반

| 영역 | 들어 있는 것 |
|---|---|
| 구조 | Router → Service → Repository, 도메인 자동 등록, 재사용하는 CRUD 기반 클래스 |
| 데이터 | PostgreSQL, MySQL, SQLite. 선택: DynamoDB, S3/MinIO, S3 Vectors |
| 백그라운드 작업 | Taskiq와 SQS, RabbitMQ 또는 인메모리 브로커 |
| 보안 | JWT 로그인, 고객용과 관리자용 토큰 분리, 관리자 화면 권한과 감사 로그 |
| 운영 | 구조화 로그, 선택적 OpenTelemetry, Slack/Discord 오류 알림, AI 사용량 기록 |

<a id="실제-사례-문서-질의응답"></a>
<a id="인터페이스"></a>

실제 모델을 호출하려면 `pydantic-ai` extra를 설치하고 공급자, 모델, 자격 증명을 설정하세요.
방법은 [설정 레퍼런스](reference.md)에 있습니다. [MCP 서버](operations/mcp-server.md)는
별도 프로세스이며 기본으로 꺼져 있습니다.

<a id="ai-네이티브-개발"></a>

## AI 협업 하네스

하네스는 코딩 에이전트에게 이 프로젝트의 작업 방식을 알려 주는 파일 모음입니다.
"order 도메인에 필터링되는 목록 API를 추가해 줘"라는 요청은 이렇게 진행됩니다.

1. **계획.** `/plan-feature`가 API 계약과 바뀔 계층을 정리합니다. 계획은 사람이 검토합니다.
2. **실행.** 사람이 `/execute-plan`을 시작합니다. `add-api` 스킬과 저장소에 이미 있는
   패턴을 따릅니다.
3. **검증.** 에이전트가 테스트를 추가하고 계획에 적힌 검사를 실행합니다. 계획에 없는 것이
   필요하면 멈추고 알려야 합니다.
4. **리뷰.** 사람이 변경 내용을 검토합니다. `/sync-guidelines`가 관련 문서를 맞춥니다.

Codex에서는 같은 스킬을 `$plan-feature`처럼 `$`로 시작합니다. 궁금한 점이 있을 때 `/trace`는
실행 경로를 따라가고, `/why`는 어떤 결정의 이유를 찾아 줍니다.

**무엇을 강제하나요?** 커밋 훅과 CI는 도메인 계층이 인프라를 import하거나 문서 링크가 깨지는
것처럼 정해진 위반을 막습니다. 작업 절차는 안내에 그치는 것이 많고, 도구마다 지원 범위도
다릅니다. 결정은 사람이 합니다. 어디에 무엇이 적용되는지는
[운영 모델](ai/shared/target-operating-model.md)에 있습니다.

<a id="10분-안에-첫-도메인-만들기"></a>

[Claude Code·Codex 설정](ai-development.md) ·
[Antigravity](../.antigravity/rules/project-harness.md) ·
[공통 규칙](../AGENTS.md) ·
[도메인 직접 만들기](tutorial/first-domain.md)

## 한눈에 보는 아키텍처

화살표는 요청 순서가 아니라 어떤 코드가 어떤 코드를 import하는지 나타냅니다.

```mermaid
flowchart LR
    subgraph domain["src/{domain}/  (4 DDD layers)"]
        I["Interface<br/>routers · admin · worker · schemas"]
        A["Application<br/>use cases — optional"]
        D["Domain<br/>services · protocols · DTOs · value objects"]
        Inf["Infrastructure<br/>repositories · models · DI container"]
        I --> A
        A --> D
        Inf --> D
        I -. direct when no UseCase .-> D
    end

    Core["src/_core/<br/>Base classes · CoreContainer · shared VOs"]
    I --> Core
    A --> Core
    D --> Core
    Inf --> Core

    Other["Another domain"] -. via Protocol-based DIP .-> D
```

<a id="데이터-흐름--write-post--put--delete"></a>
<a id="저장소-변종"></a>

읽기와 쓰기 흐름은 [아키텍처 가이드](ai/shared/architecture-diagrams.md)
([SVG 버전](assets/architecture/))에 있습니다.

<a id="왜-이-블루프린트인가"></a>
<a id="비교"></a>

## 나에게 맞을까?

비즈니스 도메인이 여러 개이고, API와 함께 워커나 관리자 화면이 필요하며, AI로 코드를 바꿀 때
팀이 같은 규칙을 쓰고 싶다면 잘 맞습니다. 대신 폴더 구조, 의존성 주입 컨테이너, 계획·리뷰
절차를 익혀야 합니다.

다른 출발점이 더 나을 수도 있습니다.

| 원하는 것 | 살펴볼 것 |
|---|---|
| React 프런트엔드와 배포 설정까지 포함 | [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) |
| ORM, DB, API 방식을 골라 생성 | [s3rius/FastAPI-template](https://github.com/s3rius/FastAPI-template) |
| OAuth, 요청 제한, 캐시와 떼어 낼 수 있는 기능 | [Fastro (benavlabs)](https://github.com/benavlabs/FastAPI-boilerplate) |
| Next.js 프런트엔드가 있는 AI 채팅 제품 | [Full-Stack AI Agent Template](https://github.com/vstorm-co/full-stack-ai-agent-template) |
| 목적이 하나인 작은 API | [기본 FastAPI](https://fastapi.tiangolo.com/tutorial/) |

이 중에는 코딩 에이전트용 지침을 함께 제공하는 것도 있습니다. 자세한 내용:
[선택 가이드](comparison.md) · [도입 가이드](adoption.md).

## 더 읽을거리

| 만들기 | 이해하기 |
|---|---|
| [첫 도메인 튜토리얼](tutorial/first-domain.md) | [설계 결정(ADR)](history/README.md) |
| [예제 앱](../examples/) | [작업 절차와 예외](ai/shared/target-operating-model.md) |
| [설정](reference.md) | [호환성](compatibility.md) |
| [WebSocket·SSE 가이드](tutorial/websocket.md) | [프런트엔드 협업](frontend-handoff.md) |

## 로드맵

- pgvector를 이용한 PostgreSQL 벡터 검색(시작 전).

[전체 로드맵](reference.md#roadmap)과 [열린 이슈](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues)를 참고하세요.

<a id="contributing"></a>

## 기여하기

AI 도구를 쓰든 안 쓰든 기여를 환영합니다. 이렇게 시작해 보세요.

- **예제 앱 추가.** [예제](../examples/)는 작고 본 코드와 분리되어 있으며, 여러 개가 기여자의
  작품입니다.
- **이슈 고르기.** 처음 하기 좋은 작업에는
  [`good first issue`](https://github.com/Mr-DooSun/fastapi-agent-blueprint/labels/good%20first%20issue) 라벨이 붙습니다. 열린 것이 없으면
  [열린 이슈](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues) 중 하나를 골라 댓글을 남겨 주세요.
- **헷갈렸던 문서 고치기.** 질문은 [Discussions](https://github.com/Mr-DooSun/fastapi-agent-blueprint/discussions)에 남겨 주세요.

개발 환경 준비부터 머지까지의 과정은
[첫 PR 안내](../CONTRIBUTING.md#your-first-pull-request)에 있습니다(영어).

기여해 주신 [@aiedwardyi](https://github.com/aiedwardyi),
[@Naman9245](https://github.com/Naman9245),
[@Aydeing](https://github.com/Aydeing),
[@Ayushhh26](https://github.com/Ayushhh26),
[@vraj2131](https://github.com/vraj2131),
[@ZachDreamZ](https://github.com/ZachDreamZ),
[@naveenb-ai](https://github.com/naveenb-ai),
[@Diyaaa-12](https://github.com/Diyaaa-12),
[@siddhanttiwari19](https://github.com/siddhanttiwari19),
[@optsimauth](https://github.com/optsimauth),
[@kapilrc](https://github.com/kapilrc) 님께
감사드립니다. 전체 명단은 [기여자 페이지](https://github.com/Mr-DooSun/fastapi-agent-blueprint/graphs/contributors)에 있습니다.

## 라이선스

[MIT](../LICENSE)
