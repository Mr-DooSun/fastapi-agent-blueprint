# Todo Example

A minimal CRUD example mirroring the [`src/user/`](../../src/user/) layout.
> **Note:** Reference code only. Not auto-wired. To run it, copy into `src/todo/` or add a manual bootstrap call.
## Endpoints

- `POST /v1/todo` — Create a todo
- `GET /v1/todos` — List all todos
- `GET /v1/todo/{todo_id}` — Get a todo by ID
- `PUT /v1/todo/{todo_id}` — Update a todo
- `DELETE /v1/todo/{todo_id}` — Delete a todo

## Running the Example

Run these from the repository root, after `make setup`.

### 1. Copy the example to `src/`

Since the blueprint auto-discovers packages under `src/` on boot:

```bash
cp -r examples/todo src/todo
```

### 2. Start the server

```bash
cp -n _env/quickstart.env.example _env/quickstart.env   # keeps an existing file
rm -f ./quickstart.db  # Wipes the old SQLite database so the new table is created at boot
uv run python run_server_local.py --env quickstart
```

No Docker or API key is needed. The API docs are at <http://127.0.0.1:8001/docs>.

### 3. Exercise the endpoints

In a second terminal, run these in order. They assume the new database from step 2, so the first todo has ID `1`.

#### Create a todo

```bash
curl -X POST http://127.0.0.1:8001/v1/todo \
  -H "Content-Type: application/json" \
  -d '{"title": "My first todo", "description": "Try the todo example"}'
```

Response:

```json
{
  "success": true,
  "message": "Request processed successfully",
  "data": {
    "id": 1,
    "title": "My first todo",
    "description": "Try the todo example",
    "done": false,
    "createdAt": "2026-12-29T05:08:15",
    "updatedAt": "2026-12-29T05:08:15"
  }
}
```

#### List todos

```bash
curl "http://127.0.0.1:8001/v1/todos?page=1&pageSize=10"
```

`data` is a list of todos, and `pagination` holds the page details.

#### Get a todo by ID

```bash
curl http://127.0.0.1:8001/v1/todo/1
```

#### Update a todo

All fields are optional; send only the ones to change.

```bash
curl -X PUT http://127.0.0.1:8001/v1/todo/1 \
  -H "Content-Type: application/json" \
  -d '{"done": true}'
```

#### Delete a todo

```bash
curl -X DELETE http://127.0.0.1:8001/v1/todo/1
```

Response:

```json
{
  "success": true,
  "message": "Request processed successfully"
}
```

### 4. Cleanup

Stop the server with `Ctrl+C`, then remove the copied example and the database:

```bash
rm -rf src/todo
rm -f ./quickstart.db
```

## Running Tests

The unit tests use a mock repository, so they need no server or database, and no copy into `src/`:

```bash
uv run pytest tests/unit/todo/ -v
```
