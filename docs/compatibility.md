# Compatibility Matrix

## Runtime requirements

| Component | Minimum | Tested |
|---|---|---|
| Python | 3.12.9 | 3.12 (CI) |
| FastAPI | 0.164.0 | 0.170.9 |
| Starlette | 1.3.1 | 1.11.2 |
| Pydantic | 2.10 | 2.12.5 |
| SQLAlchemy | 2.0.40 | 2.0.45 |
| Alembic | 1.15.2 | 1.17.2 |
| Taskiq | 0.12.1 | 0.12.1 |
| NiceGUI (`admin` extra) | 3.12.0 | 3.12.1 |
| MCP Python SDK (`mcp` extra) | 2.4 | 2.4.1 |
| structlog | 25.0.0 | 25.5.0 |
| dependency-injector | 4.46.0 | 4.48.3 |
| pydantic-settings | 2.14.2 | 2.14.2 |

## AI tool support

| Tool | Minimum | Tested | Notes |
|---|---|---|---|
| Claude Code | 2.0.0 | 2.1.132 | Skills use `SKILL.md` frontmatter |
| Codex CLI | 0.125.0 | 0.125.0 | Skills use YAML frontmatter; `codex exec` for non-interactive |

Skills are tested against the versions in the "Tested" column. Older versions may work but are not validated. If a skill breaks after a tool upgrade, open an issue.

## Database backends

| Backend | Status | Notes |
|---|---|---|
| SQLite | Verified | Default for quickstart and tests; no external infra required. Search ignores letter case for ASCII letters only; PostgreSQL does so for other letters too, unless its locale is `C` |
| PostgreSQL 14+ | Verified | Required for `make dev`; tested via `make test-pg` |
| MySQL 8+ | Verified | `DATABASE_ENGINE=mysql`; CI runs 8.4. With its default collation, search ignores letter case and accents |
| DynamoDB | Verified | `make test-dynamo` requires DynamoDB Local container |

## Message brokers

| Broker | Status | Notes |
|---|---|---|
| InMemory (Taskiq) | Verified | Default for quickstart |
| SQS | Supported | Requires `sqs` extra + AWS credentials |
| RabbitMQ | Supported | Requires `rabbitmq` extra + running broker |

## Object storage

| Backend | Status | Notes |
|---|---|---|
| MinIO | Verified | Local dev via `docker-compose.local.yml` |
| AWS S3 | Supported | `STORAGE_TYPE=s3` + AWS credentials |

## AI / LLM providers (via PydanticAI)

| Provider | Status | Extra required | Notes |
|---|---|---|---|
| Stub (no real LLM) | Verified | — | Default for quickstart; keyword bag-of-words embedder |
| OpenAI | Supported | `pydantic-ai` | `EMBEDDING_PROVIDER=openai`, `LLM_PROVIDER=openai` |
| Anthropic | Supported | `pydantic-ai-anthropic` | `LLM_PROVIDER=anthropic` |
| AWS Bedrock | Supported | `pydantic-ai` + `aws` | `LLM_PROVIDER=bedrock` |
| Google | Supported | `pydantic-ai-google` | `LLM_PROVIDER=google` |
| Ollama | Supported | `pydantic-ai` | Local inference |

## Operating systems

| OS | Status | Notes |
|---|---|---|
| macOS (Apple Silicon / Intel) | Verified | Primary development platform. `cryptography` (a core dependency through `pymysql[rsa]`) has no Intel macOS wheels since 49.0, so on Intel it is built from source, which needs Rust and OpenSSL |
| Linux (Ubuntu 22.04+, Debian 12+) | Verified | CI runs on `ubuntu-latest` |
| Windows (WSL2) | Best-effort | POSIX hooks require WSL2; native Windows not supported |
| Windows (native) | Not supported | Pre-commit hooks use POSIX shell; contributions welcome |

## Python version policy

Only Python 3.12+ is supported. The blueprint uses `match` statements, `TypeVar` with upper bounds (PEP 695-adjacent), and Pydantic v2 discriminated unions that require 3.12 behavior.

CI runs Python 3.12 only. Python 3.13 and 3.14 are expected to work; open an issue if you hit a version-specific problem.

On Python 3.15 the `admin`, `pydantic-ai`, `pydantic-ai-duckduckgo` and `otel` extras install ([#553](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues/553)), checked on Linux with 3.15.3. Some locked packages have no 3.15 wheels and are built from source, so you need a C compiler even without extras. Every install builds `asyncpg`, `greenlet`, `markupsafe` and `gitignore-parser` (pure Python); the lock has `cffi` 2.1.1 on Python 3.15, which has 3.15 wheels. `admin` also builds `httptools`, `pyyaml` and `uvloop`, and `pydantic-ai` also builds `regex`. `otel` builds nothing more: the lock has `grpcio` 1.86.1 on Python 3.15, which has 3.15 wheels.

## Upgrading

See [CHANGELOG.md](../CHANGELOG.md) for version-by-version changes and migration notes. The `[0.x]` series follows FastAPI's convention: MINOR bumps may include breaking changes with a documented migration path.
