# Adding a WebSocket endpoint

How to add a WebSocket endpoint to a domain of this blueprint, explained with a working
example: [`examples/streaming_chat/`](../../examples/streaming_chat/), a chat whose
answer arrives in pieces. Its [README](../../examples/streaming_chat/README.md) shows how
to run it and lists every message and close code.

The server ships without a WebSocket endpoint of its own. The example runs only after you
copy it to `src/`.

Use a WebSocket when both sides send messages over time. For one question and one answer,
a REST endpoint is simpler and gets logging, error responses and OpenAPI for free.

## Where the code goes

| Layer | File in the example | What it does |
|---|---|---|
| Domain | `domain/services/streaming_chat_service.py` | Produces the answer; knows nothing about WebSockets |
| Domain | `domain/value_objects/connection_limits.py` | The limits of one connection |
| Infrastructure | `infrastructure/di/streaming_chat_container.py` | Builds the service, the limits and the login check |
| Interface | `interface/server/schemas/streaming_chat_schema.py` | One Pydantic model per message |
| Interface | `interface/server/routers/streaming_chat_router.py` | The route: dependencies, `Origin`, accept |
| Interface | `interface/server/connections/streaming_chat_connection.py` | The conversation, from the first message to the close |
| Interface | `interface/server/bootstrap/streaming_chat_bootstrap.py` | Wires the container, includes the router |

Nothing new has to be registered. The domain is discovered like any other, and
`app.include_router` takes WebSocket routes too.

## The life of a connection

```python
@router.websocket("/streaming-chat/ws")
@inject
async def streaming_chat(websocket: WebSocket, ...) -> None:
    if not _is_origin_allowed(websocket.headers.get("origin"), allowed_origins):
        await websocket.close()  # before accept(): the client gets HTTP 403
        return
    await websocket.accept()
    await StreamingChatConnection(websocket, service, auth_use_case, limits).run()
```

1. **Connect.** Refuse before `accept()` what you can already judge. The client then gets
   an HTTP error and no connection. A browser script cannot read that status; it only sees
   close code 1006. Send a reason the page should show after `accept()`, as a close code.
2. **Receive.** The example handles one message completely before it reads the next. A
   client cannot start two answers at once, and messages sent meanwhile wait.
3. **Disconnect.** A client that leaves shows up as `WebSocketDisconnect`: from
   `receive()`, or from the next `send` when an answer is on its way. Code that does
   neither does not notice, and with the `wsproto` library `send` does not notice either
   ([details](#before-you-deploy)). Do not call `close()` after it.
4. **Close.** Call `websocket.close(code, reason)` yourself. When the endpoint just
   returns, uvicorn drops the connection and the client sees 1006, a lost connection.

`contextlib.aclosing` around the stream of pieces stops the service at once when the
failed `send` ends the loop, instead of whenever Python cleans up the generator.

## Messages

Each message is a Pydantic model with a fixed `type`:

```python
class QuestionMessage(BaseRequest):
    type: Literal["question"]
    text: str = Field(min_length=1, max_length=2000)
```

Parse with `QuestionMessage.model_validate_json(raw)` and send with
`message.model_dump_json(by_alias=True)`. `BaseRequest` and `BaseResponse` give the same
camelCase names as the REST API.

FastAPI validates nothing after the connection is open, so every message has to be
validated in your code. The example answers a message it cannot read with
`{"type": "error", "code": "INVALID_MESSAGE"}` and goes on. Do not send or log the
`ValidationError` itself: its text repeats the input.

## Dependencies and the database

`Depends(Provide[...])` works as on a REST route, with one difference: dependencies are
resolved **once per connection**, not once per message. A `Factory` service lives as long
as its connection, so keep nothing in it that belongs to a single message.

Do not hold a database session for the whole connection. Repositories open a session for
each call and return it afterwards, so an idle connection holds no database connection.
Avoid a `yield` dependency that opens a session: it would stay open until the client
leaves.

The container takes the login check from the auth domain by declaring
`auth_container = providers.DependenciesContainer()`
([ADR 067](../history/067-agent-catalog-and-ledger-run-observability.md)).

## Authentication

A browser cannot set an `Authorization` header on a WebSocket. The example expects the
normal customer access token in the first message and closes the connection when none
arrives within 5 seconds.

- **Do not put the token in the URL.** Uvicorn logs the full address of every WebSocket,
  query string included, and does so through `uvicorn.error`, not through the access log
  that this repository silences.
- **`get_current_user` does not work here.** It reads the token through FastAPI's
  `HTTPBearer`, which needs an HTTP request; on a WebSocket route the handshake fails
  with 500. Call `AuthUseCase.get_current_user(token)` instead.
- **Check again later.** A connection can outlive its token and its user. The example
  repeats the check for every question. An answer that has begun is completed. If your
  endpoint sends messages without being asked, repeat the check on a timer.

### Origin

CORS does not apply to WebSockets: `CORSMiddleware` lets every origin connect. The example
compares the `Origin` header with the existing `ALLOW_ORIGINS` setting:

| `ALLOW_ORIGINS` | With an `Origin` (browsers) | Without one (apps, scripts) |
|---|---|---|
| Contains `*` | Accepted. The server does not start with `*` in stg/prod | Accepted |
| A list | Accepted if listed, otherwise HTTP 403 | Accepted |
| Empty | HTTP 403 | Accepted |

Browsers send `Origin` to their own site as well. Unlike for REST, **your own site must be
in the list**. The check stops pages of other sites, not other programs, which can send
any `Origin`. It matters most if you ever authenticate with cookies.

## Limits

REST gets a body limit from `BodySizeLimitMiddleware`. It does not apply to WebSockets, so
a connection needs limits of its own. Those of the example are in `ConnectionLimits`.

They are per connection. A counter in memory would only count the connections of its own
process, so limit the number of connections per client in the reverse proxy.

The size check runs after a message has arrived. Before that, uvicorn accepts 16 MB per
message and queues up to 32 unread messages, for clients without a token too. In
production, lower both:

```bash
uvicorn src._apps.server.app:app --ws-max-size 65536 --ws-max-queue 4
```

The options apply to the whole process, and the admin dashboard uses a WebSocket too. Try
its pages with your values.

## Errors and logs

Let no exception leave the endpoint. `StreamingChatConnection.run` catches everything,
logs the type of the exception and closes with 1011. Without that:

- The registered exception handlers cannot answer, because they send an HTTP response.
- Uvicorn logs the traceback. Its message can contain what the client sent.
- An exception that is not a `BaseCustomException` triggers no Slack or Discord alert.

The example sends no alert either; it only logs.

Do not run production with `LOG_LEVEL=DEBUG`. The `websockets` library then logs every
message it receives or sends, shortened when it is long: questions, answers and parts of
the token.

`RequestLogMiddleware` skips WebSockets. The example therefore writes one
`streaming_chat_closed` record per accepted connection, with the close code. The request
ID is added as on REST. The user ID is there because the example binds it. A connection
that ends because the server shuts down is recorded with `by="client"` too, with code
1012, or 1006 while an answer is on its way.

## Tests

- **The conversation:** [`tests/unit/streaming_chat/`](../../tests/unit/streaming_chat/)
  speaks ASGI to the endpoint, without a server. Starlette's `TestClient` also has
  `websocket_connect`, but no `send` ever fails there, as it does when a connection is
  lost, and it blocks forever when an expected message does not come.
- **Time limits:** pass the limits in. A test sets the one it checks to `0`, which expires
  at once, and leaves the others far away. Nothing waits, and a slow machine changes
  nothing.
- **What only a server shows:**
  [`test_streaming_chat_server.py`](../../tests/integration/examples/test_streaming_chat_server.py)
  covers the handshake, a lost connection, the shutdown and the content of the log.

## Before you deploy

- **Install the `websockets` library.** Uvicorn has no WebSocket support of its own.
  Without a library, every connection gets 404 and the log says `No supported WebSocket
  library detected`. That is the case in the default Docker image. The `admin` extra
  happens to bring in `websockets`; the dev group alone only brings in `wsproto`. Add
  `websockets` to your dependencies:

  ```bash
  uv add websockets
  ```

  Uvicorn prefers `websockets` when both are installed. With `wsproto` alone, uvicorn
  0.40 does not apply `--ws-max-size`, and a `send` to a client that has left does not
  fail. The example then produces the answer to its end for nobody, which costs money with
  a real LLM and delays a shutdown.
- **Forward the upgrade in the proxy**, as for the admin
  ([containers](../operations/containers.md#behind-a-reverse-proxy)), and use `wss://`.
- **Shutdown.** Uvicorn closes open connections with code 1012 and waits for the endpoints
  to return. Code that sleeps or computes without touching the connection delays the
  shutdown for as long as it runs. `--timeout-graceful-shutdown` sets an upper limit.
  Clients should reconnect after 1012.

## Sending to many clients

The example answers only the client that asked. To send a message to several clients, you
could keep the open connections in a `Singleton`, but that reaches only the clients of the
same process. With more than one worker or container, the processes need a broker between
them, such as Redis pub/sub. This repository does not include one.
