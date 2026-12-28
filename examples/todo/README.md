# Todo Example

A minimal CRUD example mirroring the [`src/user/`](../../src/user/) layout.
It shows a zero-infrastructure domain built from the default Router -> Service ->
Repository layers.

> **Note:** Reference code only. Not auto-wired. Copy it into `src/todo/` to
> run it with the quickstart server.

## Endpoints

- `POST /v1/todo` - Create a todo
- `GET /v1/todos` - List all todos
- `GET /v1/todo/{todo_id}` - Get a todo by ID
- `PUT /v1/todo/{todo_id}` - Update a todo
- `DELETE /v1/todo/{todo_id}` - Delete a todo

## Run The Example

### 1. Copy the example to `src/`

```bash
cp -r examples/todo src/todo
```

### 2. Start the quickstart server

```bash
rm -f ./quickstart.db
make quickstart
```

The server listens on `http://127.0.0.1:8001`. The quickstart schema creates the
new `todo` table on startup. Keep this terminal open and run the next commands
from a second terminal in the repository root.

### 3. Exercise the endpoints

Create a todo:

```bash
curl -sS -X POST http://127.0.0.1:8001/v1/todo \
  -H "Content-Type: application/json" \
  -d '{"title": "My first todo", "description": "Try the todo example"}'
```

List todos:

```bash
curl -sS http://127.0.0.1:8001/v1/todos
```

Get the todo by ID (the first row in a fresh database has ID `1`):

```bash
curl -sS http://127.0.0.1:8001/v1/todo/1
```

Update the todo:

```bash
curl -sS -X PUT http://127.0.0.1:8001/v1/todo/1 \
  -H "Content-Type: application/json" \
  -d '{"title": "My first todo", "description": "Updated description", "done": true}'
```

Delete the todo:

```bash
curl -sS -X DELETE http://127.0.0.1:8001/v1/todo/1
```

### 4. Cleanup

Stop the server with `Ctrl+C`, then remove the copied domain and quickstart
database:

```bash
rm -rf src/todo
rm -f ./quickstart.db
```

## Running Tests

Run the unit tests:

```bash
pytest tests/unit/todo/ -v
```
