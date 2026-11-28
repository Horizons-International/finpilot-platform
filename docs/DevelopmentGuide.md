# Development guide

## Environment

- Python 3.12+.
- uv and the committed lockfile.
- Docker Compose v2 for the recommended PostgreSQL/pgvector environment.
- PostgreSQL with pgvector for host-run API and integration tests.

The active backend is under `backend/`. Commands below that reference `uv` and
Alembic should be run from that directory unless stated otherwise. The top-level
[README](../README.md) and [backend setup guide](../backend/README.md) explain the
complete Docker-first setup.

## First-time host environment setup

```bash
cd backend
uv sync --locked
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env`. Edit `.env` with a dedicated
local PostgreSQL DSN, unique `SECRET_KEY` and safe bootstrap admin credentials.
Never commit `.env` files or real secrets.

## Database and local API

Ensure PostgreSQL has the vector extension and the target database is
disposable/local. From `backend/`:

```bash
uv run alembic upgrade head
uv run python -m admin_script.seed_admin
uv run uvicorn app.main:app --reload
```

Use Docker Compose if installing pgvector locally is not practical.

## Choosing synchronous or asynchronous code

FinPilot has two SQLAlchemy engines and session factories. New request-facing
database workflows should normally use the native async path when the complete
call chain can be asynchronous:

- Route: `async def`.
- Dependency: `get_async_db()` from `app.core.database`.
- Session: `AsyncSession`.
- Service/repository: async implementation using `await` for database I/O.
- Provider/storage calls: async clients, or an explicit thread-pool boundary
  where the adapter only offers blocking I/O.

The synchronous path remains appropriate for established synchronous workers,
scripts, and selected endpoints/services whose blocking storage or export
contract is intentionally retained. Use `get_db()` and `Session` consistently
through that path. Do not inject a synchronous session into an async service or
call a sync ORM service directly from an `async def` handler.

A route being declared `async def` is not enough to make it non-blocking. Audit
every function it calls, including dependencies, service helpers, ORM access,
filesystem operations and provider SDKs. If a synchronous provider/storage
adapter must be used from async code, offload only that blocking operation with
`starlette.concurrency.run_in_threadpool`; keep database persistence on the
`AsyncSession` path.

Do not migrate methods just for naming consistency. A sync worker or a genuinely
blocking endpoint may remain sync until the entire workflow has a meaningful
async implementation. Conversely, do not use `AsyncSession.run_sync` to wrap a
whole legacy service as a shortcut around native async repository/service work.

## Async SQLAlchemy rules

1. Keep one `AsyncSession` per request or independent job unit of work. Let the
   FastAPI `get_async_db()` dependency close request sessions; jobs should open
   and close their own `AsyncSessionLocal` context.
2. Never use one `AsyncSession` concurrently from multiple coroutines. In
   particular, do not pass one session to multiple operations launched with
   `asyncio.gather`. Give independent tasks independent sessions or execute
   operations sequentially.
3. Await SQLAlchemy execution and persistence methods (`execute`, `scalars`,
   `scalar`, `flush`, `commit`, `refresh`, `delete`, etc.). A forgotten `await`
   can leave work unexecuted or create typing/runtime defects.
4. Avoid implicit lazy relationship loading. Use `selectinload`, `joinedload`,
   explicit queries or scalar projections for data required after the initial
   query. Serialize ORM objects while required attributes are loaded. This
   prevents async `MissingGreenlet` failures.
5. Remember that rollback and commit affect ORM state. Refresh or re-query data
   when the subsequent logic requires database-generated or expired values.
   `AsyncSessionLocal` currently uses `expire_on_commit=False`, but code should
   not rely on stale instances after rollback or external transaction changes.
6. Bind tenant identity from authenticated/trusted context. Reject a mismatch
   with an existing `db.info["tenant_id"]`; use
   `resolve_async_tenant_id()` in async tenant-scoped services/repositories
   where appropriate.
7. Keep transactions short. Do not hold database locks or an open transaction
   while waiting on AI, OCR, email, HTTP or slow storage providers when the
   workflow can safely commit/release and persist the outcome afterward.

A small async route shape looks like this:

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

This is only a structural example. Real routes must also enforce role access,
tenant filtering, response schemas and project-specific error handling.

## Provider and storage boundaries

Prefer a native async provider client when one is available and supported by the
project's adapter. A synchronous SDK call made directly inside `async def`
blocks the event loop. If a synchronous adapter must be retained, isolate its
blocking method in `run_in_threadpool` and keep timeout/retry/cancellation
behavior explicit. For local storage, `BaseStorage` remains synchronous; async
file services offload filesystem work rather than performing blocking file I/O
on the event loop.

For AI orchestration, reserve subscription quota before calling a billable AI
provider. Record token/timing/error telemetry afterwards with subscription
metering disabled for that telemetry write, so a single request is not charged
twice. A telemetry failure after a completed provider response must not silently
rewrite the interaction's successful state as a provider failure.

## Tests and static checks

Set `DATABASE_URL` and `TEST_DATABASE_URL` to the dedicated test database. The
test configuration creates both sync and async SQLAlchemy test engines from the
test DSN and overrides both `get_db()` and `get_async_db()` for API tests. Use
PostgreSQL with pgvector and apply migrations before running the suite.

From `backend/`:

```bash
uv run pytest tests/unit -q
uv run pytest tests/integration -q
uv run pytest -q
uv run ruff check .
uv run black --check .
uv run mypy .
```

Use `@pytest.mark.anyio` for focused coroutine-level tests where appropriate.
For API integration tests, the shared FastAPI `client` fixture overrides both
session dependencies, so requests can exercise async and sync routes against the
test database. Test success, validation, authorization, cross-tenant access,
provider errors, quota exhaustion, rollback and side-effect behavior. Never
point the suite at production or a shared reviewer database.

## Making a change

1. Create a focused feature branch.
2. Inspect the existing route, dependency, schema, model, repository, service and
   test patterns for that domain.
3. Decide deliberately whether the path should be async or synchronous; trace
   all database and external I/O calls before choosing.
4. Define tenant ownership and authorization before implementing the happy path.
5. Add model/schema/repository/service/API changes with a migration where needed.
6. Add unit and PostgreSQL integration tests for success and negative/security
   paths, including session/transaction and provider-failure cases.
7. Update feature and architecture documentation and configuration templates.
8. Run migrations, tests, Ruff, Black and MyPy.
9. Inspect the full diff, remove generated files/secrets, commit and open a PR.
10. Resolve CI findings for the exact commit before merging.

## Pre-commit note

The checked-in pre-commit configuration pins Ruff, Black and MyPy hooks. It also
contains a local pytest executable path specific to a Windows virtual
environment. On another platform, review or adapt that local hook rather than
assuming the same path exists.

## Useful operational resources

See [architecture](Architecture.md), [database standards](DatabaseStandards.md),
[async database access](../backend/docs/async-database-access.md),
[connection pools](../backend/docs/database-connection-pools.md),
[deployment](../deploy/README.md), [security testing](../security-testing/README.md),
[performance](../performance/README.md) and
[disaster recovery](disaster-recovery/README.md).
