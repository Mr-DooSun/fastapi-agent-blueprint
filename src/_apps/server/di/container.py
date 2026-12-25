from dependency_injector import containers, providers

from src._core.infrastructure.di.core_container import CoreContainer
from src._core.infrastructure.discovery import register_domain_containers


def create_server_container() -> containers.DynamicContainer:
    """Dynamically create the server DI container.

    Auto-registers containers for all domains detected by discover_domains(),
    so this file does not need modification when adding a new domain.
    """
    container = containers.DynamicContainer()
    container.core_container = providers.Container(CoreContainer)

    register_domain_containers(container)

    return container
