# Contributing to FastAPI Agent Blueprint

Thank you for your interest in contributing. The first section is all you need for a first pull request.

**AI tools are optional.** The repository ships settings for Claude Code, Codex and others, but you can do everything below with an editor and a terminal. CI checks the same things whichever way you work.

## Your first pull request

1. **Pick a task.**
   - An issue labeled [`good first issue`](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues?q=is%3Aopen+label%3A%22good+first+issue%22) (small and scoped) or [`help wanted`](https://github.com/Mr-DooSun/fastapi-agent-blueprint/issues?q=is%3Aopen+label%3A%22help+wanted%22).
   - A documentation error: a broken link, a stale example, a missing step. No issue needed.
   - A new [example](examples/README.md). Open an issue first so two people do not build the same one.

   If both lists are empty, or you have your own idea, open a [Discussion](https://github.com/Mr-DooSun/fastapi-agent-blueprint/discussions) before writing much code.
2. **Claim it.** Comment on the issue that you are working on it. Ask your questions there.
3. **Set up.** You need Python 3.12.9 to 3.14, [uv](https://docs.astral.sh/uv/), Git and `make`. On Windows, use WSL2. Docker is only needed to run against PostgreSQL.

   Fork the repository on GitHub, then:

   ```bash
   git clone https://github.com/<your-username>/fastapi-agent-blueprint.git
   cd fastapi-agent-blueprint
   make setup                      # dependencies and pre-commit hooks
   git switch -c fix/short-description
   ```

   CI rejects a branch that is not named `{type}/{description}` in lowercase, with a type from [Commit convention](#commit-convention): for example `fix/allow-header-405` or `docs/todo-readme`.
4. **Make the change**, with a test if behavior changes. To see it running on SQLite with no external services:

   ```bash
   cp -n _env/quickstart.env.example _env/quickstart.env   # keeps an existing file
   uv run python run_server_local.py --env quickstart      # http://127.0.0.1:8001/docs
   ```

   Do not use `make quickstart` here. It is for [trying the project](docs/quickstart.md) and uninstalls optional packages that `make setup` added, so the tests in step 5 then fail to start. If you already ran it, run `make setup` again.
5. **Run the checks.**

   ```bash
   uv run pre-commit run --all-files   # lint, format, architecture rules, doc links
   make test                           # all tests, on SQLite in memory
   ```

   `make check` is a faster loop with the same lint and format scope, but it skips the integration tests, so it can still pass while CI fails.
6. **Open the pull request** against `main` and fill in the [template](.github/pull_request_template.md). See [what to fill in](#what-to-fill-in-on-the-pull-request). Keep "Allow edits by maintainers" checked.

### What to fill in on the pull request

| Template part | What to do |
|---|---|
| Intent / ticket | One sentence and the issue number (`Fixes #123` if it fully solves it) |
| Risk floor | Paste the result of `uv run python tools/review_packet.py --base origin/main` |
| Files to review first, Verification, Not verified | Which files matter, the commands you ran with their results, and what you could not check |
| Change Summary, Type of Change, Checklist | Fill in as usual |
| Review and Sync | Write `n/a`; these lines track the maintainer's ticket workflow |
| `## Governor Footer` | Leave it as it is (`trigger: no`), unless you changed [project rules or AI tool settings](#changing-project-rules-or-ai-tool-settings) |

### What review looks like

- **First response within 1–3 days.** One person maintains this project. If something is urgent, say so in a comment on the pull request.
- On your first pull request, CI may wait until the maintainer approves the run.
- Expect a round or two of comments. The maintainer may also push small fixes to your branch.

These came up most often in earlier reviews. Checking them first saves a round:

- **Run the real thing, not only mocked tests.** A plain `AsyncMock` accepts a method that does not exist; use `AsyncMock(spec=...)`.
- **Run every command in a README you wrote**, top to bottom, and paste real responses. API keys are camelCase (`createdAt`).
- **In `examples/`, names must match the folder name**, or the copy into `src/` is silently skipped. See [`examples/README.md`](examples/README.md).
- **Use relative links**, never a path on your own machine.
- **Commit with an email that is on your GitHub account**, so the contribution is credited to you.

---

## Development setup

`make setup` above is enough for most changes. To run the server against PostgreSQL with migrations (needs Docker):

```bash
cp _env/local.env.example _env/local.env
make dev
```

<details>
<summary>Manual setup (without Make)</summary>

```bash
# Create virtual environment and install dependencies
uv venv --python 3.12
uv sync --group dev --extra admin --extra aws

# Install pre-commit hooks
uv run pre-commit install
uv run pre-commit install --hook-type commit-msg

# Set up environment variables
cp _env/local.env.example _env/local.env

# Start PostgreSQL
docker compose -f docker-compose.local.yml up -d postgres

# Run migrations and start the server
uv run alembic upgrade head
uv run python run_server_local.py --env local
```
</details>

If `uv` picks Python 3.15, some packages are compiled from source and need a C compiler. To skip that, run `UV_PYTHON=3.14 make setup`.

## Project structure

See [`docs/reference.md`](docs/reference.md#project-structure) for the full project structure.

Each domain follows a consistent layout:

```
src/{domain}/
├── domain/           # Business logic, DTOs, Protocols, Services
├── infrastructure/   # Repository, Model, DI Container
├── interface/        # Router, Request/Response DTOs, Admin, Worker
└── application/      # UseCase (optional, for complex orchestration)
```

To add a domain, follow the [10-minute tutorial](docs/tutorial/first-domain.md). Claude Code users can run `/new-domain {name}` instead.

## Architecture guardrails

These apply to all code, however it was written. Pre-commit hooks enforce some of them; review covers the rest.

- **No infrastructure imports in the domain layer.** Use Protocols (dependency inversion).
- **Model objects must not leave the Repository.** Convert to a DTO with `model_validate(model, from_attributes=True)`.
- **No Mapper classes.** Convert inline.
- **No Entity pattern.** DTOs only ([ADR 004](docs/history/004-dto-entity-responsibility.md)).

The full shared rules are in [AGENTS.md](AGENTS.md); you do not need to read them for a small change.

## Tests and type checks

```bash
make test                      # all tests, SQLite in memory
uv run pytest tests/unit/ -v   # unit tests only
make test-pg                   # against PostgreSQL (Docker, _env/local.env)
make test-dynamo               # against DynamoDB Local (Docker, _env/local.env)
```

Tests for optional features skip when the extra is not installed. CI installs most extras and runs the tests on SQLite, PostgreSQL and MySQL.

CI also runs `pyright`, the only type checker here, over the scope in `[tool.pyright] include`. If you changed `src/`, run it with the extras CI uses:

```bash
uv sync --group dev --extra admin --extra aws --extra sqs --extra rabbitmq --extra pydantic-ai --extra pydantic-ai-anthropic --extra otel --extra mcp
uv run pyright
```

Add a suppression only for a framework contract you cannot annotate around, write the reason at the call site, and account for it in `tests/unit/tools/test_pyright_scope.py`.

Examples under `examples/` need only a unit test, not the full production test set.

The `doc-links` hook scans **every** Markdown file on every commit, so renaming a heading can fail because of a link in a file you did not touch. Run it alone with `uv run python tools/check_doc_links.py`.

## Commit convention

Format: `type: description` or `type(scope): description`. An issue reference is optional: `type: description (#N)`.

```
feat: new feature
fix: bug fix
refactor: code restructuring
docs: documentation changes
chore: build/tooling changes
test: test additions or changes
ci: CI/CD changes
perf: performance improvement
style: code style (formatting, whitespace)
i18n: internationalization
```

A `commit-msg` hook rejects other messages.

## Changing project rules or AI tool settings

This section applies only if your pull request touches one of these: `AGENTS.md`, `CLAUDE.md`, `docs/ai/shared/`, `docs/history/` (including new ADRs), `.claude/`, `.codex/`, `.agents/`, `.antigravity/`, `.gemini/`, `.github/workflows/`, the pull request template, `.pre-commit-config.yaml`, or the lint and type settings in `pyproject.toml`. The exact list and its exceptions are in [governor-paths.md](docs/ai/shared/governor-paths.md). Please open an issue before starting such a change.

Such a pull request also needs:

- **An independent review and a filled `## Governor Footer`.** CI fails without it, and `[skip-governor-footer]` is not accepted here. The `reviewer` field takes a tool name (cross-tool review), `self-structured` (apply the [Self-Structured Review Checklist](docs/ai/shared/skills/review-pr.md#self-structured-review-checklist) yourself and put the evidence in the pull request; no AI tool is required), or `human:<github-handle>`.
- **Related docs updated in the same change.** With an AI tool, run `/sync-guidelines` (Claude Code) or `$sync-guidelines` (Codex CLI).
- **English only** in these files.

## Code of Conduct

Please read our [Code of Conduct](CODE_OF_CONDUCT.md) before contributing.

## Note on commit history

This project was migrated from a private repository. Issue numbers in early commit messages (for example `[#57]`, `[#64]`) refer to the original repository, not to issues here.

---

# Reference for AI tool users and maintainers

You can skip everything below for a normal contribution.

## AI Collaboration Entry Points

Start from [AGENTS.md](AGENTS.md), which is the canonical source for shared rules.

Tool-specific harness files:
- Claude: [CLAUDE.md](CLAUDE.md), [.mcp.json](.mcp.json), [.claude/settings.json](.claude/settings.json)
- Codex: [.codex/config.toml](.codex/config.toml), [.codex/hooks.json](.codex/hooks.json), [.agents/skills](.agents/skills)

Do not duplicate shared architecture rules into tool-specific docs. Update `AGENTS.md` first, then adjust the harness docs that reference it.
Shared workflow references that both tools consume live under [docs/ai/shared](docs/ai/shared).
When running `/sync-guidelines` or `$sync-guidelines`, do not stop at automatic doc edits. The final result must explicitly include `project-dna`, `AUTO-FIX`, `REVIEW`, and `Remaining`.

The blocking `context-budget` pre-commit hook checks tracked harness bytes. Run
`uv run python tools/check_context_budget.py` after synchronization; failures name
the source line and the destination for detail. Sync dates record content changes,
so leave unchanged files alone. Budget increases require governor-changing review
([ADR 059](docs/history/059-harness-context-byte-budgets.md)).

## Claude Minimum Setup

```bash
uv sync --group dev
```

Verification:
- Confirm `.mcp.json` contains `context7`
- Run Claude in the repo and verify hooks/plugins load normally

## Codex Minimum Setup

1. Trust the project in Codex.
2. Confirm `.codex/config.toml` is present and committed.
3. Confirm `.codex/hooks.json` and `.agents/skills/` are present and committed.
4. Run the following from the repository root:

```bash
codex mcp list
codex mcp get context7
codex debug prompt-input -c 'project_doc_max_bytes=32768' "healthcheck" | rg -o '## Drift Management'
codex execpolicy check --rules .codex/rules/fastapi-agent-blueprint.rules git push origin main
```

Verification targets:
- `context7` appears in `codex mcp list`
- `codex mcp get context7` resolves the configured server
- `codex debug prompt-input` includes the final `## Drift Management` section when the project is trusted. The default 32 KiB cap truncates silently; a head-marker assertion cannot detect it. The probe explicitly tests 32 KiB; repository config provides a 64 KiB fallback
- `codex execpolicy check` returns a non-`allow` decision for protected commands

Operational notes:
- Web search stays off by default. Use `codex -p research` or `codex --search` only for live external research.
- Codex memories are personal/session-local optimization and are not part of repository governance.

### Codex Local Exception: `~/.codex/sessions` Permission Issue

If `codex debug prompt-input` fails with a sessions permission error, use a temporary `CODEX_HOME` plus a minimal trust bootstrap:

```bash
TMP_CODEX_HOME="$(mktemp -d /tmp/codex-home.XXXXXX)"
printf '[projects."%s"]\ntrust_level = "trusted"\n' "$PWD" > "$TMP_CODEX_HOME/config.toml"
CODEX_HOME="$TMP_CODEX_HOME" codex mcp list
CODEX_HOME="$TMP_CODEX_HOME" codex mcp get context7
CODEX_HOME="$TMP_CODEX_HOME" codex debug prompt-input \
  -c "projects.\"$PWD\".trust_level=\"trusted\"" \
  -c 'project_doc_max_bytes=32768' \
  "healthcheck" | rg -o '## Drift Management'
```

`CODEX_HOME` alone is not enough. Without the temporary `config.toml` trust entry, Codex will ignore the repo's `.codex/config.toml`.

### Codex `context7` Real-Use Check

Run one interactive Codex session in the trusted repo and explicitly ask it to use `context7`, for example:

```text
Use context7 to look up the latest FastAPI lifespan guidance and summarize the result.
```

Confirm that the session shows a `context7` MCP startup or tool call before treating Codex MCP setup as complete.

### Runtime hook retirement and production logging

ADR 061 retires per-edit verify reminders and command-log files; verification
and independent review remain required. `pre-commit run sensitive-logging
--all-files` blocks same-line credential names in production logger/logging/print
statements. Tests are excluded because leak corpora are intentional; passing
this lexical guard is not proof against multiline or indirect secret exposure.

The lexical logging gate also flags legitimate event names such as
`invalid_token`; it scans whole production files, not only the edited lines.
After checking the flagged code exposes no secret, use `SKIP=sensitive-logging`
for a deliberate per-run bypass, record the rationale, and run the remaining
checks. A skip is not a passed logging check. The pattern also misses logger
aliases (`log.info`), `structlog.get_logger().info`, multiline calls and indirect
flows; security review remains required for those surfaces.
