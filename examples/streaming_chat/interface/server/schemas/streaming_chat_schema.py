"""Every message of the connection. ``type`` tells them apart."""

from typing import Literal

from pydantic import Field

from src._core.application.dtos.base_request import BaseRequest
from src._core.application.dtos.base_response import BaseResponse


class AuthMessage(BaseRequest):
    type: Literal["auth"]
    access_token: str


class QuestionMessage(BaseRequest):
    type: Literal["question"]
    text: str = Field(min_length=1, max_length=2000)


class ReadyMessage(BaseResponse):
    type: Literal["ready"] = "ready"


class AnswerDeltaMessage(BaseResponse):
    type: Literal["answer_delta"] = "answer_delta"
    text: str


class AnswerDoneMessage(BaseResponse):
    type: Literal["answer_done"] = "answer_done"


class ErrorMessage(BaseResponse):
    """A mistake the client can correct. The connection stays open."""

    type: Literal["error"] = "error"
    code: Literal["INVALID_MESSAGE"]


ServerMessage = ReadyMessage | AnswerDeltaMessage | AnswerDoneMessage | ErrorMessage
