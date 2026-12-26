# Streaming Chat Example

A WebSocket endpoint that answers a question in pieces. It shows where a WebSocket
belongs in the layers, how a connection starts and ends, and how to authenticate a
browser. The answer is a fixed stand-in, so it needs no LLM key and costs nothing.

The [WebSocket guide](../../docs/tutorial/websocket.md) explains the code. For the same
layers behind a REST endpoint, compare with [`simple_chatbot`](../simple_chatbot/).

## Run it

```bash
cp -r examples/streaming_chat src/streaming_chat
make quickstart
```

The endpoint is `ws://127.0.0.1:8001/v1/streaming-chat/ws`. It does not appear in
`/docs`, because OpenAPI does not describe WebSockets.

In a second terminal, create a user:

```bash
curl -X POST http://127.0.0.1:8001/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username": "chatuser", "fullName": "Chat User", "email": "chat@example.com", "password": "Streaming-chat-1"}'
```

### From Python

Save this as `chat.py` next to the repository, not inside it, where a new Python file
restarts the server. Then run `uv run --no-sync python ../chat.py`:

```python
import asyncio
import json

import httpx
from websockets.asyncio.client import connect

LOGIN = {"username": "chatuser", "password": "Streaming-chat-1"}


async def main() -> None:
    response = httpx.post("http://127.0.0.1:8001/v1/auth/login", json=LOGIN)
    token = response.json()["data"]["accessToken"]

    async with connect("ws://127.0.0.1:8001/v1/streaming-chat/ws") as websocket:
        await websocket.send(json.dumps({"type": "auth", "accessToken": token}))
        print(await websocket.recv())
        await websocket.send(json.dumps({"type": "question", "text": "Is it on?"}))
        async for message in websocket:
            print(message)
            if json.loads(message)["type"] == "answer_done":
                break


asyncio.run(main())
```

```text
{"type":"ready"}
{"type":"answer_delta","text":"You "}
{"type":"answer_delta","text":"asked: "}
{"type":"answer_delta","text":"Is "}
{"type":"answer_delta","text":"it "}
{"type":"answer_delta","text":"on? "}
{"type":"answer_done"}
```

### From a browser

Open <http://127.0.0.1:8001/docs>, then paste this into the developer console:

```js
const login = await fetch("/v1/auth/login", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username: "chatuser", password: "Streaming-chat-1" }),
});
const { accessToken } = (await login.json()).data;

const socket = new WebSocket(`ws://${location.host}/v1/streaming-chat/ws`);
socket.onopen = () => socket.send(JSON.stringify({ type: "auth", accessToken }));
socket.onclose = (event) => console.log("closed", event.code, event.reason);
socket.onmessage = ({ data }) => {
  console.log(data);
  if (JSON.parse(data).type === "ready")
    socket.send(JSON.stringify({ type: "question", text: "Is it on?" }));
};
```

After 60 seconds without a question the console shows `closed 1008 IDLE_TIMEOUT`.

## Messages

Every message is a JSON text with a `type`.

| From | `type` | Other fields | Meaning |
|---|---|---|---|
| Client | `auth` | `accessToken` | Must be the first message |
| Client | `question` | `text`, 1 to 2,000 characters | Questions are answered one after the other |
| Server | `ready` | | The token was accepted |
| Server | `answer_delta` | `text` | One piece of the answer |
| Server | `answer_done` | | The answer is complete |
| Server | `error` | `code`: `INVALID_MESSAGE` | The message was ignored; the connection stays open |

When the server ends the connection, the close code and reason say why:

| Code | Reason | When |
|---|---|---|
| 1008 | `UNAUTHORIZED` | No valid token, an expired one, or a user who no longer exists |
| 1008 | `AUTH_TIMEOUT` | No token within 5 seconds |
| 1008 | `IDLE_TIMEOUT` | No question for 60 seconds |
| 1008 | `CONNECTION_TIMEOUT` | The connection is 10 minutes old |
| 1008 | `MESSAGE_LIMIT` | 20 messages after the token, invalid ones included |
| 1009 | `MESSAGE_TOO_BIG` | A message over 16 KB |
| 1003 | `TEXT_ONLY` | A binary message |
| 1011 | `INTERNAL_ERROR` | An error in the server |
| 1012 | | The server is shutting down |

A page from an origin that `ALLOW_ORIGINS` does not list gets HTTP 403 instead of a
connection.

## Tests

```bash
uv run pytest tests/unit/streaming_chat tests/integration/examples
```

## Clean up

```bash
rm -rf src/streaming_chat
rm -f ./quickstart.db ../chat.py
```
