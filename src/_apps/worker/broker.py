from src._core.infrastructure.di.core_container import CoreContainer

# Create and manage the broker instance via CoreContainer
container = CoreContainer()
container.db_config.add_kwargs(application_name="worker")
broker = container.broker()
