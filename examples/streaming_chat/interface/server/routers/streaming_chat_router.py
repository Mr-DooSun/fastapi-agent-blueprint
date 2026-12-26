from collections.abc import Collection

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, WebSocket

from src.auth.application.use_cases.auth_use_case import AuthUseCase

from ....domain.services.streaming_chat_service import StreamingChatService
from ....domain.value_objects.connection_limits import ConnectionLimits
from ....infrastructure.di.streaming_chat_container import StreamingChatContainer
from ..connections.streaming_chat_connection import StreamingChatConnection

router = APIRouter()


def _is_origin_allowed(origin: str | None, allowed: Collection[str]) -> bool:
    # Only browsers send an Origin, and they send it for their own site too.
    # CORSMiddleware does not look at WebSockets, so nothing else checks it.
    return origin is None or "*" in allowed or origin in allowed


@router.websocket("/streaming-chat/ws")
@inject
async def streaming_chat(
    websocket: WebSocket,
    service: StreamingChatService = Depends(
        Provide[StreamingChatContainer.streaming_chat_service]
    ),
    auth_use_case: AuthUseCase = Depends(Provide[StreamingChatContainer.auth_use_case]),
    allowed_origins: Collection[str] = Depends(
        Provide[StreamingChatContainer.allowed_origins]
    ),
    limits: ConnectionLimits = Depends(
        Provide[StreamingChatContainer.connection_limits]
    ),
) -> None:
    if not _is_origin_allowed(websocket.headers.get("origin"), allowed_origins):
        await websocket.close()  # before accept(): the client gets HTTP 403
        return
    await websocket.accept()
    await StreamingChatConnection(websocket, service, auth_use_case, limits).run()
