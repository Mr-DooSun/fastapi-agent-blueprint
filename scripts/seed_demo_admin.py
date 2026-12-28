"""Seed a demo admin that the admin-realm HTTP token API will accept.

Why this exists
---------------
`/v1/user*` is gated on `Depends(require_admin)` (#199, re-pointed to the admin
realm by #218/ADR 049), so `scripts/demo.sh` needs an admin-realm token. There is
no way to obtain one with curl alone:

- The only admin-realm HTTP routes are `/v1/admin/login|refresh|logout`. Real
  admins are created through the NiceGUI setup wizard, which has no HTTP
  equivalent.
- The quickstart bootstrap admin cannot stand in. `require_admin` rejects
  `is_bootstrap_admin` outright, and `AdminAuthUseCase.login` rejects both
  bootstrap and `password_temporary` admins before issuing a token pair.

So `make demo` died at the first `/v1/user` call with `INVALID_TOKEN`, and had
done since 2026-05-27 while the script was last touched 2026-05-06.

Rather than change the runtime — auto-seeding a privileged account with known
credentials into a shipped env profile is a security-posture decision, not a
demo fix — this script performs the two steps the wizard performs, explicitly
and only when a developer runs it:

1. `create_admin_account(...)` — a non-bootstrap admin with every page
   permission. It lands with `password_temporary=True`.
2. `change_admin_password(...)` — rewrites the credential through
   `_PasswordChangeClearTempDTO`, which clears the temporary flag. Without this
   second step `login` still refuses the account.

Guards
------
The account it creates is a real, fully privileged admin whose credentials are
committed in `scripts/demo.sh`, so it must never exist in an environment that
matters. The script therefore runs only when its target is stated clearly, and
refuses when

- `--env`, the process environment, `.env` or the final settings say `stg`/`prod`,
  whatever the other sources say;
- one source writes `ENV` or a database setting in two letter cases, because only one
  of the two values would count;
- `ENV` is stated nowhere, because the default would only be a guess;
- `_env/<env>.env` states `ENV` but leaves out a database setting that the process
  or `.env` supplies. The name would then describe one place and the database be in
  another.

Idempotent: a re-run resets the existing demo admin's credential instead of
failing on the unique-username check, so `make demo` works on a warm
`quickstart.db`.

Usage
-----
    uv run python scripts/seed_demo_admin.py --env quickstart
    uv run python scripts/seed_demo_admin.py --env quickstart --username someone
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Running a file under scripts/ puts scripts/ on sys.path[0], not the repo root,
# and the project declares no [build-system] so it is never installed as a
# distribution. Without this, `import src...` raises ModuleNotFoundError even
# from an activated .venv at the repo root.
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src._core.environment import STRICT_ENVS, normalize_env  # noqa: E402

# Fixed cross-cutting keys pre-seeded in AdminPermissionRegistry. Mirrored here
# because the registry is populated during NiceGUI admin bootstrap, which this
# script deliberately does not run (it must work without the `admin` extra).
_FIXED_PERMISSION_KEYS = ("accounts", "agents", "audit_log")

# What decides which database the account lands in.
_DATABASE_TARGET = (
    "DATABASE_ENGINE",
    "DATABASE_HOST",
    "DATABASE_PORT",
    "DATABASE_NAME",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
)

DEFAULT_USERNAME = "demoadmin"
DEFAULT_SECRET = "demoadmin123"  # noqa: S105 - demo credential, guarded above
DEFAULT_EMAIL = "demoadmin@example.com"
DEFAULT_FULL_NAME = "Demo Administrator"


def _admin_page_permission_keys() -> list[str]:
    """Page keys an admin can be granted, without importing NiceGUI.

    `_discover_and_register_pages` registers `cfg.domain_name` for every domain
    exposing `interface/admin/configs/{d}_admin_config.py`. Detecting those
    files on disk rather than importing them keeps this script runnable on a
    minimal install, where the `admin` extra is absent.
    """
    from src._core.infrastructure.discovery import discover_domains

    # Annotated: `_FIXED_PERMISSION_KEYS` is an ALL_CAPS module constant, so its
    # inferred type is a tuple of *literals* and the set would be
    # `set[Literal["accounts", ...]]` — narrow enough to reject every
    # discovered domain key added below.
    keys: set[str] = set(_FIXED_PERMISSION_KEYS)
    for domain in discover_domains():
        config = (
            _REPO_ROOT
            / "src"
            / domain
            / "interface"
            / "admin"
            / "configs"
            / f"{domain}_admin_config.py"
        )
        if config.is_file():
            keys.add(domain)
    return sorted(keys)


async def _seed(username: str, secret: str, email: str, full_name: str) -> int:
    from src._apps.server.di.container import create_server_container
    from src.admin_identity.domain.dtos.admin_identity_dto import CreateAdminAccountDTO

    # The three suppressions below have the same cause as the ones in
    # `_apps/admin/bootstrap.py`: dependency-injector resolves sub-container and
    # provider attributes dynamically, and its stubs can only type that access as
    # Provider[Any].
    container = create_server_container()
    service = container.admin_identity_container.admin_identity_service()  # pyright: ignore[reportAttributeAccessIssue]
    repository = container.admin_identity_container.admin_repository()  # pyright: ignore[reportAttributeAccessIssue]

    try:
        existing = await repository.select_data_by_username(username)
        if existing is not None:
            # Re-running the demo on a warm quickstart.db. Rewriting the
            # credential through change_admin_password also clears
            # password_temporary, which is what a token login needs.
            admin = await service.change_admin_password(existing.id, secret)
            print(f"Demo admin '{admin.username}' already existed — credential reset.")
            return admin.id

        admin = await service.create_admin_account(
            CreateAdminAccountDTO(
                username=username,
                full_name=full_name,
                email=email,
                permissions=_admin_page_permission_keys(),
            ),
            temp_password=secret,
        )
        # create_admin_account always lands password_temporary=True; login()
        # refuses such accounts, so clear the flag by rewriting the credential.
        admin = await service.change_admin_password(admin.id, secret)
        print(
            f"Demo admin '{admin.username}' created with permissions "
            f"{admin.permissions}."
        )
        return admin.id
    finally:
        # Nothing in src/ calls Database.dispose() — there is no FastAPI
        # lifespan handler — so the async engine's pool keeps the process
        # alive after the coroutine returns. A long-lived server exits by
        # process teardown; a one-shot script would just hang. Observed:
        # seeding printed its success line and never returned.
        await container.core_container.database().dispose()  # pyright: ignore[reportAttributeAccessIssue]


def _stated(source: Mapping[str, str | None]) -> dict[str, str]:
    """The non-empty values. ``Settings`` reads names in any letter case."""
    return {name.upper(): value for name, value in source.items() if value}


def _unclear_target(
    process: Mapping[str, str | None],
    dotenv: Mapping[str, str | None],
    env_file: Mapping[str, str | None],
) -> str | None:
    """Why the three sources do not name one safe target. No values: they can be
    credentials."""
    sources = {
        "the process environment": process,
        ".env": dotenv,
        "the --env file": env_file,
    }
    for place, source in sources.items():
        spellings = Counter(name.upper() for name in source)
        for name in ("ENV", *_DATABASE_TARGET):
            if spellings[name] > 1:
                return f"{place} sets {name} in more than one letter case."

    process, dotenv, env_file = map(_stated, sources.values())
    for place, source in (("the process environment", process), (".env", dotenv)):
        if normalize_env(source.get("ENV", "")) in STRICT_ENVS:
            return f"ENV in {place} names a staging or production environment."
    if not any("ENV" in source for source in (process, dotenv, env_file)):
        return "ENV is not set anywhere, so the target is unknown."
    if "ENV" in env_file:
        for name in _DATABASE_TARGET:
            if name not in env_file and (name in process or name in dotenv):
                return (
                    f"the --env file sets ENV but not {name}, which comes from "
                    "somewhere else. Set both in the file."
                )
    return None


def _refuse(reason: str) -> int:
    print(f"Refusing to seed a demo admin: {reason}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed a demo admin for make demo.")
    parser.add_argument("--env", default="quickstart")
    parser.add_argument("--username", default=DEFAULT_USERNAME)
    parser.add_argument("--secret", default=DEFAULT_SECRET)
    parser.add_argument("--email", default=DEFAULT_EMAIL)
    parser.add_argument("--full-name", default=DEFAULT_FULL_NAME)
    args = parser.parse_args()

    if normalize_env(args.env) in STRICT_ENVS:
        return _refuse(
            "--env names a staging or production environment, and this creates a "
            "fully privileged account whose credentials are committed in "
            "scripts/demo.sh."
        )

    env_file = _REPO_ROOT / "_env" / f"{args.env}.env"
    reason = _unclear_target(
        process=os.environ,
        dotenv=dotenv_values(".env"),  # where Settings looks for it
        env_file=dotenv_values(env_file),
    )
    if reason:
        return _refuse(reason)

    load_dotenv(dotenv_path=env_file, override=True)

    from src._core.config import settings

    if settings.env in STRICT_ENVS:
        return _refuse("the settings resolve to a staging or production environment.")

    asyncio.run(
        _seed(
            username=args.username,
            secret=args.secret,
            email=args.email,
            full_name=args.full_name,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
