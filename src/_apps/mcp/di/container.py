from typing import cast

from dependency_injector import containers, providers

from src._core.infrastructure.di.core_container import CoreContainer
from src._core.infrastructure.discovery import register_domain_containers


def create_mcp_container() -> containers.DynamicContainer:
    """Create the MCP process's DI container with every discovered domain."""
    container = containers.DynamicContainer()
    container.core_container = providers.Container(CoreContainer)
    db_config = cast(providers.Factory, container.core_container.db_config)
    db_config.add_kwargs(application_name="mcp")

    register_domain_containers(container)

    return container
