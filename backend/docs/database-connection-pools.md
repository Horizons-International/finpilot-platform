# Database connection pools and production capacity

FinPilot uses two SQLAlchemy engines because synchronous endpoints/workers and
native-async endpoints have different session APIs. Both engines connect to the
same PostgreSQL database, but each has an independent connection pool in **each
Python process**.

## Configuration

The settings are read from the runtime environment (for local Compose, from
`docker/.env`; for the release deployment, from the selected environment file).

| Setting | Default | Meaning |
|---|---:|---|
| `DATABASE_APPLICATION_NAME` | `finpilot` | PostgreSQL `application_name`, visible in `pg_stat_activity` |
| `DATABASE_SYNC_POOL_SIZE` | `3` | Persistent connections kept by each process's synchronous pool |
| `DATABASE_SYNC_MAX_OVERFLOW` | `2` | Temporary synchronous connections above `pool_size` |
| `DATABASE_ASYNC_POOL_SIZE` | `5` | Persistent connections kept by each process's asynchronous pool |
| `DATABASE_ASYNC_MAX_OVERFLOW` | `3` | Temporary asynchronous connections above `pool_size` |
| `DATABASE_POOL_TIMEOUT_SECONDS` | `30` | Maximum wait for a pool connection before checkout fails |
| `DATABASE_POOL_RECYCLE_SECONDS` | `1800` | Replace old connections when they are next checked out |
| `DATABASE_POOL_PRE_PING` | `true` | Check a pooled connection before using it |
| `DATABASE_POOL_LOGGING` | `false` | Enable verbose SQLAlchemy pool checkout/checkin logging for diagnosis |

The sync and async pool sizes are deliberately separate. Both pools use
`pool_pre_ping`, a finite checkout timeout and connection recycling. Recycling
is performed when a connection is checked out; it does not interrupt an active
transaction. `pool_pre_ping` can detect a stale connection before a statement,
but it cannot safely replay an application transaction that failed midway.

## Initial connection budget

The repository's Docker Compose stack currently defines three API instances
(`backend`, `backend-2`, `backend-3`) and four separate database-backed worker
processes (SLA monitor, analytics aggregator, report export, webhook delivery).
The workers currently use the synchronous session factory. API processes may
use both pools as they serve a mixture of retained synchronous and native-async
routes.

With the defaults above, if all pools are used to their configured maximum:

- One API process can open at most `(3 + 2) + (5 + 3) = 13` pooled connections.
- Three API processes can open at most `3 x 13 = 39` pooled connections.
- One worker process can open at most `3 + 2 = 5` synchronous connections.
- Four worker processes can open at most `4 x 5 = 20` pooled connections.
- The modeled maximum for those seven processes is therefore **59** connections.

This is an upper-bound capacity estimate, not a measured concurrency requirement
or universal production recommendation. An engine can be initialized without
having checked out a physical connection; count pools that the process actually
uses. Add extra API replicas, Uvicorn workers, worker replicas, scheduled jobs,
migration processes, administrative tools and other database clients. Allow
capacity for PostgreSQL administration and operational headroom. Confirm the
actual server limit rather than assuming a default value.

Use this formula when the deployment topology changes:

```text
maximum application connections =
    API process count x (sync pool maximum + async pool maximum)
  + sync-only worker process count x sync pool maximum
  + async-only worker process count x async pool maximum
  + other database clients

sync pool maximum  = DATABASE_SYNC_POOL_SIZE + DATABASE_SYNC_MAX_OVERFLOW
async pool maximum = DATABASE_ASYNC_POOL_SIZE + DATABASE_ASYNC_MAX_OVERFLOW
```

Each Uvicorn worker process has its own independent pools too. Do not raise
PostgreSQL `max_connections` or application pool limits blindly. More
connections consume database memory and scheduling resources; measure pool
waiting, query duration and PostgreSQL headroom first.

## Inspecting pool status

`get_database_pool_status()` in `app.core.database` reports the sync and async
pool counters **for the Python process in which the function runs** without
opening a connection. It can be useful when called inside the API process, for
example through a temporary, authenticated, internal-only diagnostic hook that
executes in that same worker.

Important: a command such as
`docker compose exec backend uv run python -c "...get_database_pool_status()..."`
starts a separate Python process. Its counters describe that short-lived
process's newly initialized pools, **not** the already-running Uvicorn worker's
live pools. Do not use that command as evidence of live API pool checkout
pressure. The same applies to running the command directly on the host while
the API runs in Docker.

For live database-side connection counts, use PostgreSQL's `pg_stat_activity`:

```sql
SHOW max_connections;

SELECT
    application_name,
    state,
    wait_event_type,
    wait_event,
    count(*) AS connections
FROM pg_stat_activity
WHERE datname = current_database()
GROUP BY application_name, state, wait_event_type, wait_event
ORDER BY application_name, state, wait_event_type, wait_event;
```

`DATABASE_APPLICATION_NAME` is passed to psycopg for both engines. Give it a
role- or instance-specific value through the runtime environment where possible
(for example, `finpilot-api-1`, `finpilot-api-2`, `finpilot-api-3`,
`finpilot-report-worker`). This makes it easier to distinguish pools in
`pg_stat_activity`. The shared Compose `.env` intentionally provides a common
default; override it per service if you need per-container attribution.

To investigate pool checkout/checkin behavior for the actual API process,
temporarily set `DATABASE_POOL_LOGGING=true` for the affected service and restart
that service. Inspect its logs while the workload runs. This is verbose and
should normally be disabled after diagnosis; do not leave it enabled indefinitely
in a high-volume production deployment.

## Session and transaction practices

- Keep one SQLAlchemy `Session` or `AsyncSession` per request or worker unit of
  work. Never share one `AsyncSession` concurrently between tasks.
- Close sessions promptly. The FastAPI dependencies in `app.core.database`
  close sync and async sessions at the end of their dependency scope. Jobs must
  create and close their own sessions.
- Match the route/service stack to the session type. Do not run synchronous ORM
  work directly inside `async def` handlers or services.
- Do not hold a database transaction open while waiting for external HTTP, AI,
  email, OCR or storage providers. Read/claim the data, commit or release locks,
  perform the external work, then open a suitable transaction to persist the
  result where the workflow permits it.
- Keep worker batches bounded. A long-lived worker process may reuse its engine
  and pool, but each unit of work should release its session before sleeping or
  waiting for the next item.
- Do not retry arbitrary writes after a connection error unless the operation
  is explicitly idempotent and the transaction outcome is known.

## Readiness behavior

`/ready` verifies both the synchronous and asynchronous database paths with
small `SELECT 1` queries. A failure in either pool returns HTTP 503. `/health`
remains a lightweight process liveness endpoint and does not require PostgreSQL.

## Rollout guidance

1. Back up the database and deploy pool settings to a non-production environment
   first.
2. Check that both `/ready` and `/health` pass.
3. Run representative sync and async workloads; inspect PostgreSQL connection
   counts and enable pool logging temporarily when deeper checkout diagnostics
   are needed.
4. Watch pool checkout timeouts, PostgreSQL connection count, query latency,
   CPU and memory. Increase pool sizes only when measurements show waiting for
   connections is the bottleneck and PostgreSQL has safe spare capacity.
5. Repeat the connection-budget calculation whenever API replicas, Uvicorn
   workers, background workers or other database clients change.

The configured defaults are a conservative starting point for the current
repository Compose topology. They still need validation against the target
PostgreSQL instance, actual workload, connection limits and available memory.
