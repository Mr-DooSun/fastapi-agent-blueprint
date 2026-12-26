"""The streaming chat example on a real server, with a real client.

The unit tests speak ASGI. What only a server shows is here: the handshake, a lost
connection, the shutdown, and what reaches the server's log.
"""

from __future__ import annotations

import asyncio
import json
import re
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt
import pytest

from .test_copyflow_smoke import CASES, _build_shadow, _smoke_env

pytest.importorskip("websockets", reason="comes with the `admin` extra")

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

_JWT_SECRET = "streaming-chat-test-secret-0123456789"  # noqa: S105
_ORIGIN = "https://app.example"
# A test that waits this long has failed. No passing test waits for it.
_GUARD_SECONDS = 30
# About 50 seconds of answer. The tests end the connection right after it began.
_LONG_QUESTION = "w " * 1000

# The port is bound here and reported, so no other process can take it.
_SERVER = """
import socket, uvicorn
from src._apps.server.app import app

listener = socket.create_server(("127.0.0.1", 0))
print("PORT", listener.getsockname()[1], flush=True)
uvicorn.Server(uvicorn.Config(app, log_config=None)).run(sockets=[listener])
"""


@dataclass
class ExampleServer:
    process: subprocess.Popen[bytes]
    log_path: Path
    database: Path
    port: int = 0
    tokens: list[str] = field(default_factory=list)

    @property
    def log(self) -> str:
        return self.log_path.read_text()

    def wait_until[T](self, check: Callable[[], T | None]) -> T:
        deadline = time.monotonic() + _GUARD_SECONDS
        while time.monotonic() < deadline:
            if result := check():
                return result
            time.sleep(0.02)
        raise AssertionError(f"timed out; server log:\n{self.log}")

    def register(self) -> str:
        """Create a user and return the access token."""
        name = f"user{uuid4().hex[:8]}"
        request = urllib.request.Request(  # noqa: S310
            f"http://127.0.0.1:{self.port}/v1/auth/register",
            data=json.dumps(
                {
                    "username": name,
                    "fullName": "Test User",
                    "email": f"{name}@example.com",
                    "password": "Streaming-chat-1",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=_GUARD_SECONDS) as response:  # noqa: S310
            token = json.load(response)["data"]["accessToken"]
        self.tokens.append(token)
        return token

    def connect(self, **options: Any) -> connect:
        url = f"ws://127.0.0.1:{self.port}/v1/streaming-chat/ws"
        return connect(url, open_timeout=_GUARD_SECONDS, **options)

    def closed_records(self) -> list[dict[str, Any]]:
        records = [
            json.loads(line) for line in self.log.splitlines() if line.startswith("{")
        ]
        return [r for r in records if r["event"] == "streaming_chat_closed"]


@contextmanager
def _serve(tmp_path: Path) -> Iterator[ExampleServer]:
    case = next(case for case in CASES if case.id == "streaming_chat")
    _build_shadow(tmp_path, case)
    log_path = tmp_path / "server.log"
    environment = _smoke_env(tmp_path, case) | {
        "LOG_LEVEL": "INFO",
        "LOG_JSON_FORMAT": "true",
        "DATABASE_ECHO": "false",
        "ALLOW_ORIGINS": json.dumps([_ORIGIN]),
        "JWT_SECRET_KEY": _JWT_SECRET,
    }
    with log_path.open("wb") as log:
        process = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _SERVER],
            cwd=tmp_path,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    server = ExampleServer(process, log_path, tmp_path / "smoke.db")

    def reported_port() -> int | None:
        assert process.poll() is None, server.log
        match = re.search(r"^PORT (\d+)$", server.log, re.MULTILINE)
        return int(match[1]) if match else None

    try:
        server.port = server.wait_until(reported_port)
        yield server
    finally:
        process.kill()
        process.wait()


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ExampleServer]:
    with _serve(tmp_path_factory.mktemp("streaming_chat")) as server:
        yield server


async def _receive(client: ClientConnection) -> dict[str, Any]:
    return json.loads(await asyncio.wait_for(client.recv(), _GUARD_SECONDS))


async def _log_in(client: ClientConnection, token: str) -> None:
    await client.send(json.dumps({"type": "auth", "accessToken": token}))
    assert await _receive(client) == {"type": "ready"}


async def _ask(client: ClientConnection, text: str) -> dict[str, Any]:
    """Return the first piece of the answer."""
    await client.send(json.dumps({"type": "question", "text": text}))
    return await _receive(client)


async def _closed(client: ClientConnection) -> tuple[int, str]:
    """Read until the server closes; return its code and reason."""
    try:
        while True:
            await _receive(client)
    except ConnectionClosed as exc:
        assert exc.rcvd is not None, "the connection was lost, not closed"
        return exc.rcvd.code, exc.rcvd.reason


@pytest.mark.asyncio
async def test_a_conversation_leaves_one_record_without_its_content(
    server: ExampleServer,
):
    token = server.register()
    before = len(server.closed_records())
    async with server.connect() as client:
        await _log_in(client, token)
        answer = [await _ask(client, "PRIVATE-QUESTION")]
        while answer[-1] != {"type": "answer_done"}:
            answer.append(await _receive(client))
    assert "PRIVATE-QUESTION " in [piece.get("text") for piece in answer]

    record = server.wait_until(lambda: server.closed_records()[before:])[0]
    subject = jwt.decode(token, options={"verify_signature": False})["sub"]
    assert (record["by"], record["code"]) == ("client", 1000)
    assert record["user_id"] == subject
    assert record["request_id"]
    assert "PRIVATE-QUESTION" not in server.log
    assert token not in server.log


@pytest.mark.asyncio
async def test_an_unreadable_message_does_not_reach_the_log(server: ExampleServer):
    before = len(server.closed_records())
    async with server.connect() as client:
        await client.send(json.dumps({"type": "auth", "accessToken": ["PRIVATE-A"]}))
        assert await _closed(client) == (1008, "UNAUTHORIZED")
    async with server.connect() as client:
        await _log_in(client, server.register())
        await client.send(json.dumps({"type": "question", "text": ["PRIVATE-B"]}))
        assert await _receive(client) == {"type": "error", "code": "INVALID_MESSAGE"}

    server.wait_until(lambda: len(server.closed_records()) == before + 2)
    assert "PRIVATE-A" not in server.log
    assert "PRIVATE-B" not in server.log


@pytest.mark.asyncio
async def test_a_lost_connection_ends_the_answer(server: ExampleServer):
    before = len(server.closed_records())
    async with server.connect() as client:
        await _log_in(client, server.register())
        assert await _ask(client, _LONG_QUESTION) == {
            "type": "answer_delta",
            "text": "You ",
        }
        client.transport.abort()  # no close message

    record = server.wait_until(lambda: server.closed_records()[before:])[0]
    assert (record["by"], record["code"]) == ("client", 1006)
    assert "Traceback" not in server.log


@pytest.mark.asyncio
async def test_a_deleted_user_gets_no_further_answer(server: ExampleServer):
    token = server.register()
    user_id = jwt.decode(token, options={"verify_signature": False})["sub"]
    async with server.connect() as client:
        await _log_in(client, token)
        with sqlite3.connect(server.database) as database:
            database.execute("DELETE FROM refresh_token WHERE user_id = ?", (user_id,))
            database.execute('DELETE FROM "user" WHERE id = ?', (user_id,))
        await client.send(json.dumps({"type": "question", "text": "still there?"}))
        assert await _closed(client) == (1008, "UNAUTHORIZED")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "secret"),
    [
        ({"exp": datetime.now(UTC) - timedelta(hours=1)}, _JWT_SECRET),
        ({"type": "refresh"}, _JWT_SECRET),
        ({}, "another-secret-another-secret-another"),
    ],
    ids=["expired", "refresh token", "forged"],
)
async def test_only_a_valid_access_token_is_accepted(
    server: ExampleServer, changes: dict[str, Any], secret: str
):
    claims = jwt.decode(server.register(), options={"verify_signature": False})
    token = jwt.encode(claims | changes, secret, algorithm="HS256")
    async with server.connect() as client:
        await client.send(json.dumps({"type": "auth", "accessToken": token}))
        assert await _closed(client) == (1008, "UNAUTHORIZED")


@pytest.mark.asyncio
async def test_a_foreign_origin_is_refused_before_the_connection_opens(
    server: ExampleServer,
):
    async with server.connect(origin=_ORIGIN) as client:
        await _log_in(client, server.register())
    with pytest.raises(InvalidStatus) as refused:
        async with server.connect(origin="https://evil.example"):
            pass
    assert refused.value.response.status_code == 403


@pytest.mark.asyncio
async def test_a_shutdown_closes_idle_and_answering_connections(tmp_path: Path):
    with _serve(tmp_path) as server:
        async with server.connect() as idle, server.connect() as answering:
            token = server.register()
            await _log_in(idle, token)
            await _log_in(answering, token)
            await _ask(answering, _LONG_QUESTION)

            server.process.send_signal(signal.SIGTERM)

            assert (await _closed(idle))[0] == 1012
            assert (await _closed(answering))[0] == 1012
        # It would take longer than this if it waited for the answer to end.
        server.process.wait(_GUARD_SECONDS)
        assert "Traceback" not in server.log
        assert len(server.closed_records()) == 2
