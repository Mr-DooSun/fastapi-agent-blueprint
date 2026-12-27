from __future__ import annotations

from src._core.domain.value_objects.prompt_snapshot import PromptSnapshot


def inline_snapshot(name: str, default: str) -> PromptSnapshot:
    """The snapshot for a prompt served from code.

    Public so an operator-editable provider can reuse it on its degraded path:
    the ledger must not claim an edited version for a call that ran on the
    code text.
    """
    return PromptSnapshot(name=name, content=default, source="inline")


class InlinePromptProvider:
    """The prompt is always the text shipped in code.

    The default of an agent built without a provider. ``CoreContainer.prompt_provider`` is
    ``DbPromptProvider`` (#451), which returns the same snapshot if the database has
    no edited version or cannot be read.
    """

    async def get_active(self, name: str, *, default: str) -> PromptSnapshot:
        return inline_snapshot(name, default)
