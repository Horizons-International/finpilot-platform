# Async database access in FinPilot

This guide describes the native async persistence conventions used by
request-facing FinPilot services. It complements the [Architecture](../../docs/Architecture.md),
[Database Standards](../../docs/DatabaseStandards.md) and
[connection-pool guide](database-connection-pools.md).

## 1. Two session factories, one database

`backend/app/core/database.py` defines both persistence paths:

| Component | Purpose |
|---|---|
| `engine` / `SessionLocal` | Synchronous SQLAlchemy engine and factory |
| `get_db()` | Yields a request-scoped synchronous `Session` |
| `async_engine` / `AsyncSessionLocal` | Async SQLAlchemy engine and factory |
| `get_async_db()` | Yields a request-scoped `AsyncSession` |

Both engines connect to the same PostgreSQL database and use the same model
metadata and Alembic migrations. They have independent connection pools in
each Python process. Pool sizing is not shared between the two engines.

## 2. Use the async request path consistently

For new database-backed API work that benefits from async I/O, use the following
chain:

1. Declare the route `async def`.
2. Inject `AsyncSession` with `Depends(get_async_db)` or use an existing async
   dependency factory from `app.core.async_dependencies` or a feature-specific
   dependency module.
3. Inject the session into an async service; do not construct a hidden sync
   session inside the service.
4. Use async repositories and await all SQLAlchemy I/O.
5. Return a response schema after loading all attributes required for
   serialization.

Example structure:

```python
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db


async def list_records(
    db: AsyncSession = Depends(get_async_db),
):
    result = await db.scalars(select(SomeModel))
    return list(result.all())
```

Real route implementations must also establish authenticated tenant context,
enforce role/permission rules, apply tenant filters and return the project's
response envelope. The example is not a replacement for those controls.

## 3. Service and repository responsibilities

- Services own business rules, orchestration and documented transaction
  boundaries.
- Repositories own query composition and persistence operations.
- Repositories should not commit transactions unexpectedly when their caller
  owns a larger unit of work.
- Use explicit `flush`, `commit`, `rollback` and `refresh` operations where the
  service contract requires them.
- Keep tenant scope explicit. Reject a new tenant ID if the session is already
  bound to a different tenant; use `resolve_async_tenant_id()` from
  `app.repositories.async_tenant_scoped_repository` where appropriate.
- Do not use `AsyncSession.run_sync` to wrap a complete legacy ORM service as a
  shortcut. Convert the service/repository path to native async, or keep the
  workflow deliberately synchronous.

## 4. Async ORM pitfalls

### Lazy loading and `MissingGreenlet`

In async SQLAlchemy, ordinary attribute access cannot implicitly await a lazy
relationship query. If response serialization or a helper accesses an unloaded
relationship, SQLAlchemy can raise `MissingGreenlet`.

Load required relationships explicitly using `selectinload` / `joinedload`, or
issue a separate awaited query/projection. Ensure response-building code uses
attributes that have already been loaded. Do not assume that adding `await` to
the top-level service method will make later attribute access safe.

### Session concurrency

An `AsyncSession` is mutable transaction state and must not be shared across
concurrent tasks. Do not pass one request session into multiple `asyncio.gather`
branches. Run operations sequentially on that session, or give independent
concurrent work independent sessions and transactions.

### Transaction scope

Keep transactions short. Do not hold database locks or open transactions while
waiting for slow AI, HTTP, OCR, email or storage calls when the business flow
allows the database transaction to be released. Be explicit about what remains
committed if an external operation fails.

## 5. Synchronous boundaries that remain intentional

FinPilot is async-first for a growing share of database-backed request paths,
but not every path should be converted mechanically.

- Existing synchronous jobs and scripts retain explicit synchronous session
  lifecycles until their worker contract is deliberately migrated.
- Selected report-export creation/download and local-file download handlers
  remain synchronous because the current service/storage contract performs
  blocking work or may generate small exports inline.
- `BaseStorage` is synchronous. Async file/document services offload blocking
  filesystem operations using `run_in_threadpool`.
- A synchronous third-party SDK used from async code must be isolated from the
  event loop with a thread-pool boundary. Prefer a native async client where
  the project supports one.

Do not call a synchronous database service directly inside an async route.

## 6. Tenant context

Tenant identity comes from trusted authentication/dependency context, not from
an arbitrary request-body field. An async service must not silently overwrite
a tenant already stored in `AsyncSession.info`. Reject a mismatch before
queries or writes begin. Keep all reads, relationship traversals and writes
scoped to the same tenant, including child resources and history rows.

## 7. Async testing conventions

The shared test setup in `backend/tests/conftest.py` creates sync and async test
engines from `TEST_DATABASE_URL`. The FastAPI `client` fixture overrides both
`get_db()` and `get_async_db()`, allowing endpoint integration tests to exercise
both route types against the disposable PostgreSQL test database.

Use `@pytest.mark.anyio` for focused coroutine-level tests where direct async
service behavior is the subject. Use the existing FastAPI `client` fixture for
HTTP/authentication/role/tenant integration behavior. Include tests for:

- successful result and response serialization;
- invalid input and expected domain errors;
- tenant mismatch and cross-tenant resource access;
- provider failure, timeout and rollback behavior;
- subscription quota exhaustion before expensive provider work;
- one usage/metering event per accepted request;
- background side effects and idempotency where relevant.

From `backend/`, the usual checks are:

```powershell
uv run pytest tests/unit -q
uv run pytest tests/integration -q
uv run ruff check .
uv run black --check .
uv run mypy .
```

Use a dedicated disposable PostgreSQL database with pgvector. Never run tests
against production or real customer data.

## 8. Operational implications

The sync and async engines each own a pool per process. A request path moved to
`AsyncSession` now consumes async-pool capacity, but the process may still need
the sync pool for retained handlers or worker code. Count API replicas, worker
processes and maximum pool sizes when checking PostgreSQL connection budgets.
Do not increase pool sizes without measuring pool waits, active connections,
query latency and PostgreSQL headroom. See
[Database connection pools and production capacity](database-connection-pools.md).
