"""Domain auto-discovery utility.

Automatically detects domain packages under src/ so that DI Containers
and Bootstrap can load domains without manual registration.

Reference: Uses the same scan pattern as load_models() in migrations/env_utils.py.
"""

import importlib
from pathlib import Path

from dependency_injector import containers, providers


def discover_domains() -> list[str]:
    """Auto-detect valid domain packages under src/.

    A valid domain must satisfy:
    - Directory name does not start with '_' or '.'
    - Contains __init__.py
    - Contains infrastructure/di/{name}_container.py

    Returns:
        Alphabetically sorted list of domain names.
    """
    src_path = Path(__file__).parent.parent.parent  # src/
    domains = []

    for item in sorted(src_path.iterdir()):
        if item.name.startswith(("_", ".")) or not item.is_dir():
            continue
        if not (item / "__init__.py").exists():
            continue

        container_file = item / "infrastructure" / "di" / f"{item.name}_container.py"
        if container_file.exists():
            domains.append(item.name)

    return domains


def to_class_name(domain_name: str) -> str:
    """Convert a snake_case domain name to PascalCase.

    Examples:
        >>> to_class_name("user")
        'User'
        >>> to_class_name("user_profile")
        'UserProfile'
    """
    return "".join(word.capitalize() for word in domain_name.split("_"))


def load_domain_container(domain_name: str):
    """Dynamically load a domain's DI Container class.

    Args:
        domain_name: Domain name (e.g. "user").

    Returns:
        Container class (e.g. UserContainer).
    """
    module_path = f"src.{domain_name}.infrastructure.di.{domain_name}_container"
    module = importlib.import_module(module_path)
    class_name = f"{to_class_name(domain_name)}Container"
    return getattr(module, class_name)


class DomainWiringError(RuntimeError):
    """A domain container declares a sibling domain that cannot be wired."""


_SIBLING_SUFFIX = "_container"


def _declared_siblings(container_cls) -> list[str]:
    """Domains ``container_cls`` declares as ``{domain}_container``."""
    return [
        name.removesuffix(_SIBLING_SUFFIX)
        for name, provider in container_cls.providers.items()
        if isinstance(provider, providers.DependenciesContainer)
        and name.endswith(_SIBLING_SUFFIX)
        and name != "core_container"
    ]


def register_domain_containers(container: containers.DynamicContainer) -> None:
    """Attach every discovered domain container to ``container``.

    ``container.core_container`` must already be set; every domain receives it.

    A domain that needs another domain's *instance* rather than a second copy of
    its class declares ``{domain}_container = providers.DependenciesContainer()``
    and receives that domain's container from this same tree. The case that needs
    it is process-local state: the in-memory vector store behind ``docs`` lives in
    one Singleton, so a consumer that built its own would always search an empty
    store (#455). Stateless dependencies such as a repository are still built in
    the consumer's own container.

    Raises:
        DomainWiringError: a declared domain does not exist, or domains declare
            each other in a cycle.
    """
    classes = {name: load_domain_container(name) for name in discover_domains()}
    done: set[str] = set()

    def register(name: str, path: tuple[str, ...]) -> None:
        if name in path:
            raise DomainWiringError(
                "domain containers declare each other in a cycle: "
                + " -> ".join((*path, name))
            )
        if name in done:
            return
        siblings = _declared_siblings(classes[name])
        for sibling in siblings:
            if sibling not in classes:
                raise DomainWiringError(
                    f"domain {name!r} declares '{sibling}{_SIBLING_SUFFIX}', but "
                    f"there is no domain {sibling!r} under src/"
                )
            register(sibling, (*path, name))
        dependencies = {
            f"{sibling}{_SIBLING_SUFFIX}": getattr(
                container, f"{sibling}{_SIBLING_SUFFIX}"
            )
            for sibling in siblings
        }
        setattr(
            container,
            f"{name}{_SIBLING_SUFFIX}",
            providers.Container(
                classes[name],
                core_container=container.core_container,
                **dependencies,
            ),
        )
        done.add(name)

    for name in classes:
        register(name, ())
