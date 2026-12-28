<p align="center">
  <img alt="FastAPI Agent Blueprint logo" src="docs/assets/logo.png" width="170">
</p>

<h1 align="center">FastAPI Agent Blueprint</h1>

<p align="center">
  <b>A FastAPI backend that people and AI coding agents can build on together.</b><br>
  API, background worker and admin UI around the same business logic,<br>
  with the project's rules written in the repo and key ones checked in CI.
</p>

<p align="center">
  <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint/actions/workflows/ci.yml"><img src="https://github.com/Mr-DooSun/fastapi-agent-blueprint/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.12.9%20to%203.14-blue.svg" alt="Python 3.12.9 to 3.14"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="MIT License"></a>
  <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint"><img src="https://img.shields.io/github/stars/Mr-DooSun/fastapi-agent-blueprint?style=social" alt="GitHub stars"></a>
</p>

<p align="center">
  <a href="#quickstart"><b>Quickstart</b></a>
  · <a href="#how-it-compares">Is it a fit?</a>
  · <a href="#contributing">Contribute</a>
  · <a href="https://github.com/Mr-DooSun/fastapi-agent-blueprint/generate">Use this template</a>
  · <a href="docs/README.ko.md">한국어</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/admin-dashboard-dark.png">
    <img alt="Admin dashboard after both demos: record counts, new records per day, and the state of each infrastructure service" src="docs/assets/admin-dashboard-light.png" width="820">
  </picture>
</p>

<p align="center"><em>The built-in admin UI after the quickstart and both demos: SQLite, in-memory services, no API keys.</em></p>

## What you get

- **One place for business logic.** Each domain has its own folder. Its services
  serve the HTTP API, Taskiq background tasks and NiceGUI admin pages.
- **A local start without infrastructure.** SQLite, in-memory services and stub AI
  models run first. Add PostgreSQL, MySQL, S3, SQS or a real model when you need it.
- **AI features to build on.** A reusable RAG pipeline with citations, a multi-agent
  example, a usage log for AI calls, and an optional MCP server.
- **Rules your coding agent can follow.** Shared instructions and 17 task skills for
  Claude Code and Codex, plus an Antigravity setup. You can also work without AI tools.

<a id="try-it-in-60-seconds"></a>

## Quickstart

You need Python **3.12.9 to 3.14**, [uv](https://docs.astral.sh/uv/), Git, `make`
and `curl`. The demos also need `python3` on your PATH. You do not need Docker, a cloud account or an API key.

**Terminal 1: start the backend**

```bash
git clone https://github.com/Mr-DooSun/fastapi-agent-blueprint.git
cd fastapi-agent-blueprint
make quickstart
```

**Terminal 2: from the same folder, run the demos**

```bash
make demo       # sign-up, tokens, and user create/update/delete
make demo-rag   # upload documents, ask a question, get an answer with citations
```

Then open:

- **API docs:** <http://127.0.0.1:8001/docs>
- **Admin UI:** <http://127.0.0.1:8001/admin>. After `make demo`, sign in as
  `demoadmin` / `demoadmin123`. On a fresh database, `admin` / `admin` opens the
  first-admin setup instead.

> [!NOTE]
> If your default Python is 3.15, run `UV_PYTHON=3.14 make quickstart`. The admin UI
> does not install on 3.15 yet ([#553](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues/553)).

These logins and settings are for local evaluation only. Use a fresh clone:
`make quickstart` can remove optional packages from an existing development setup.
Next steps: [quickstart details](docs/quickstart.md) ·
[full walkthrough](docs/canonical-demo.md) ·
[development setup](docs/reference.md#local-development-with-postgresql).

<a id="platform-in-action"></a>

## See it running

<table>
<tr>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/admin-agents-dark.png">
    <img alt="Agents page: the research_assistant workflow drawn as classify, retrieve, summarise, answer, with a Run sample button" src="docs/assets/admin-agents-light.png" width="100%">
  </picture>
</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/admin-docs-query-dark.png">
    <img alt="Docs query page: a question, an answer built from three documents, and its citations" src="docs/assets/admin-docs-query-light.png" width="100%">
  </picture>
</td>
</tr>
<tr>
<td><b>Agents.</b> Workflows defined in code, with sample runs. The diagram needs the <code>pydantic-ai</code> extra.</td>
<td><b>Document Q&amp;A.</b> The default stub shows retrieval and citations without calling a model.</td>
</tr>
</table>

<details>
<summary>Watch the API demo in a terminal (GIF, 0.9 MB)</summary>

<!-- Regenerate with `make demo-gif` whenever scripts/demo.sh changes. -->
![Terminal recording: sign-up, admin login, and creating and listing users](docs/assets/cast/demo.gif)

</details>

## Backend foundation

| Area | Included |
|---|---|
| Structure | Router → Service → Repository, automatic domain registration, reusable CRUD base classes |
| Data | PostgreSQL, MySQL and SQLite; optional DynamoDB, S3/MinIO and S3 Vectors |
| Background work | Taskiq with SQS, RabbitMQ or an in-memory broker |
| Security | JWT sign-in, with separate customer and admin tokens; admin page permissions and an audit log |
| Operations | Structured logs, optional OpenTelemetry, Slack/Discord error alerts, AI usage records |

<a id="ai-use-case-document-qa-srcdocs"></a>
<a id="interfaces"></a>

To call a real model, install the `pydantic-ai` extra and set a provider, a model and
its credentials: see the [configuration reference](docs/reference.md). The
[MCP server](docs/operations/mcp-server.md) is a separate process and is off by default.

## AI collaboration harness

The harness is the set of files that tells a coding agent how this project works.
For "add a filtered list endpoint to the order domain", it goes like this:

1. **Plan.** `/plan-feature` clarifies the API contract and which layers change.
   You review the plan.
2. **Execute.** You start `/execute-plan`. It uses the `add-api` skill and the
   patterns already in the repo.
3. **Verify.** The agent adds tests and runs the plan's checks. If it needs something
   outside the plan, it should stop and tell you.
4. **Review.** You review the diff. `/sync-guidelines` updates affected docs.

In Codex, the same skills start with `$`, such as `$plan-feature`. For questions,
`/trace` follows an execution path and `/why` finds the reason for a decision.

**What is enforced?** Commit hooks and CI block specific violations, such as a domain
layer importing infrastructure or a broken documentation link. Many workflow steps are
reminders only, and support differs by tool. People still make the decisions. The
[operating model](docs/ai/shared/target-operating-model.md) lists what applies where.

[Set up Claude Code or Codex](docs/ai-development.md) ·
[Antigravity](.antigravity/rules/project-harness.md) ·
[Shared rules](AGENTS.md) ·
[Build a domain by hand](docs/tutorial/first-domain.md)

## Architecture at a glance

Arrows show which code imports which, not the order of a request.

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

<a id="data-flow--write-post--put--delete"></a>
<a id="storage-variants"></a>

Read and write flows are in the [architecture guide](docs/ai/shared/architecture-diagrams.md)
([SVG versions](docs/assets/architecture/)).

<a id="why-this-blueprint"></a>
<a id="how-it-compares"></a>

## Is it a fit?

It suits a backend with several business domains, an API plus a worker or admin UI, and
a team that wants shared rules for AI-assisted changes. The cost is learning the
folder layout, the dependency-injection containers and the plan/review workflow.

Another starting point may suit you better:

| If you want | Look at |
|---|---|
| A React frontend and deployment setup included | [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) |
| To pick the ORM, database and API style in a generator | [s3rius/FastAPI-template](https://github.com/s3rius/FastAPI-template) |
| OAuth, rate limiting, caching and removable features | [Fastro (benavlabs)](https://github.com/benavlabs/FastAPI-boilerplate) |
| An AI chat product with a Next.js frontend | [Full-Stack AI Agent Template](https://github.com/vstorm-co/full-stack-ai-agent-template) |
| A small, single-purpose API | [Plain FastAPI](https://fastapi.tiangolo.com/tutorial/) |

Some of these also ship instructions for coding agents. More detail:
[selection guide](docs/comparison.md) · [adoption guide](docs/adoption.md).

## Learn more

| Build | Understand |
|---|---|
| [First domain tutorial](docs/tutorial/first-domain.md) | [Design decisions (ADRs)](docs/history/README.md) |
| [Example apps](examples/) | [Workflow and exceptions](docs/ai/shared/target-operating-model.md) |
| [Configuration](docs/reference.md) | [Compatibility](docs/compatibility.md) |
| [WebSocket and SSE guide](docs/tutorial/websocket.md) | [Frontend handoff](docs/frontend-handoff.md) |

## Roadmap

- PostgreSQL vector search with pgvector (not started).

See the [full roadmap](docs/reference.md#roadmap) and the
[open issues](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues).

## Contributing

Contributions are welcome, with or without AI tools. Good ways to start:

- **Add an example app.** The [examples](examples/) are small and separate from the
  main code, and several came from contributors.
- **Pick an issue.** Starter tasks carry the
  [`good first issue`](https://github.com/Mr-DooSun/fastapi-agent-blueprint/labels/good%20first%20issue) label. If none is open, choose
  any [open issue](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues) and comment on it.
- **Fix a doc** that confused you, or ask in
  [Discussions](https://github.com/Mr-DooSun/fastapi-agent-blueprint/discussions).

[Your first pull request](CONTRIBUTING.md#your-first-pull-request) covers setup and
the steps up to a merge.

Thank you to [@aiedwardyi](https://github.com/aiedwardyi),
[@Naman9245](https://github.com/Naman9245),
[@Aydeing](https://github.com/Aydeing),
[@Ayushhh26](https://github.com/Ayushhh26),
[@vraj2131](https://github.com/vraj2131),
[@ZachDreamZ](https://github.com/ZachDreamZ),
[@naveenb-ai](https://github.com/naveenb-ai),
[@Diyaaa-12](https://github.com/Diyaaa-12),
[@siddhanttiwari19](https://github.com/siddhanttiwari19),
[@optsimauth](https://github.com/optsimauth)
and [@kapilrc](https://github.com/kapilrc)
for contributing. Everyone is on the [contributors page](https://github.com/Mr-DooSun/fastapi-agent-blueprint/graphs/contributors).

## License

[MIT](LICENSE)
