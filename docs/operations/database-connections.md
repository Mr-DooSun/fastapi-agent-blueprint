# Database Connections in `stg` and `prod`

With `ENV=stg` or `ENV=prod`, no request waits for the database without a limit. The
other environments set no limit. Migrations use their own connection and are not limited
either.

## Limits

| What | PostgreSQL | MySQL |
|---|---|---|
| Open a connection and log in | 10 s | 10 s |
| A query that only reads | 30 s, then the server ends it | 30 s, then the server ends it |
| Any other statement | 30 s, then the server ends it | 35 s, then the client gives up |
| Waiting for a lock | 30 s | 30 s |
| An open transaction that does nothing | 5 minutes | no limit |
| No answer at all | about 37 s | 35 s |

A request that reaches a limit gets a `500`, or a `503` from `/health/db`. The next one
gets a working connection.

The limits are fixed. Split a statement that needs longer into batches, or run it outside
the application.

### MySQL

- When the client gives up, the server may go on with the statement for a while. It is
  not committed, unless the statement was the `COMMIT` itself: then the result is unknown.
- `SELECT SLEEP(n)` returns `1` after 30 seconds instead of failing.
- MariaDB has no equivalent of the setting for reading queries, so the 35 seconds of the
  client apply there. MariaDB is not tested.

## Connections That Die Without a Word

A NAT gateway or load balancer can drop an idle connection without telling either side.
Before a connection leaves the pool it is therefore checked, and a check without an answer
within 5 seconds renews the whole pool. The request that notices it takes about 5 seconds
longer on MySQL and 7 on PostgreSQL, and then succeeds. On PostgreSQL, each other dead
connection in the pool costs one later request about 2 seconds.

If you see this often, set `DATABASE_POOL_RECYCLE` (seconds) below the idle limit of the
network, so that old connections are replaced before they are used.

This was measured with a proxy that silently discards all data, not with a real NAT
gateway or load balancer.
