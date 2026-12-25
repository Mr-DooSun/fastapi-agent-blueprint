from src._core.exceptions.base_exception import BaseCustomException


class ResearchWorkflowUnavailableException(BaseCustomException):
    """The packages the workflow runs on are not installed."""

    def __init__(self) -> None:
        super().__init__(
            status_code=503,
            message=(
                "The research assistant needs the pydantic-ai extra. "
                "Install it with: uv sync --extra pydantic-ai"
            ),
            error_code="RESEARCH_WORKFLOW_UNAVAILABLE",
        )
