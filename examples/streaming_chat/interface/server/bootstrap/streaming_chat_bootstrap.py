from fastapi import FastAPI

from ....infrastructure.di.streaming_chat_container import StreamingChatContainer
from ..routers import streaming_chat_router


def bootstrap_streaming_chat_domain(
    app: FastAPI, streaming_chat_container: StreamingChatContainer
) -> None:
    streaming_chat_container.wire(modules=[streaming_chat_router])
    app.include_router(streaming_chat_router.router, prefix="/v1")
