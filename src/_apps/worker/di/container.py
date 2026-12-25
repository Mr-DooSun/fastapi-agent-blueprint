from dependency_injector import containers

from src._core.infrastructure.discovery import register_domain_containers


def create_worker_container(core_container) -> containers.DynamicContainer:
    """Dynamically create the worker DI container.

    Args:
        core_container: CoreContainer instance injected from outside.
            The worker shares the CoreContainer created in broker.py.
    """
    container = containers.DynamicContainer()
    container.core_container = core_container

    register_domain_containers(container)

    return container
