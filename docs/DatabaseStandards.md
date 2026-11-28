# Database standards

## Database platform

PostgreSQL is the primary relational database. SQLAlchemy 2 is used for ORM and
session management; psycopg is the PostgreSQL driver; Alembic tracks schema
revisions. The migration history uses pgvector, so the PostgreSQL server must
have the vector extension installed. The provided development Compose file
uses `pgvector/pgvector:pg17`.

FinPilot has synchronous and asynchronous SQLAlchemy engines connected to the
same PostgreSQL schema. Both paths use the same model metadata and Alembic
migration history; they do not represent separate databases or schemas.

## Session selection and ownership

Choose the session API to match the complete execution path:

| Use case | Session/dependency | Expected call style |
|---|---|---|
| Async database-backed API route | `AsyncSession` via `get_async_db()` | `async def`; await SQLAlchemy I/O |
| Retained synchronous API route/service | `Session` via `get_db()` | `def`; synchronous SQLAlchemy I/O |
| Existing synchronous worker/script | `Session` / `SessionLocal` | Explicit create/use/close lifecycle |
| Async background unit of work | `AsyncSession` / `AsyncSessionLocal` | `async with` lifecycle; await I/O |

Do not inject `Session` into an async service or issue blocking synchronous
queries directly on the event loop. Do not share an `AsyncSession` between
concurrent coroutines; SQLAlchemy sessions represent mutable transaction state
and are not concurrency-safe. Each request or independent worker unit of work
owns its own session.

The FastAPI dependencies in `backend/app/core/database.py` establish request
session lifetimes. `get_db()` yields a synchronous `Session`; `get_async_db()`
yields an `AsyncSession` from `AsyncSessionLocal`. Services and repositories
should receive the session from the dependency rather than opening hidden
sessions of their own for normal request work.

## Transaction ownership

Services coordinate multi-step operations and own the relevant transaction or
commit boundary. Repositories should encapsulate query/persistence operations
without unexpectedly committing an outer transaction. Keep commit/rollback
behavior explicit in service contracts and tests.

For jobs, create and close sessions explicitly and ensure rollback/cleanup is
performed when exceptions occur. Do not retain a request-scoped session after
the request ends.

Keep transactions short. Avoid holding locks or an open transaction while
waiting on external HTTP, AI, OCR, email or storage providers. Where the domain
workflow permits it, read/claim data, commit or release locks, perform external
work, and open a suitable transaction to persist the result. Do not retry an
arbitrary write after a connection failure unless it is idempotent and the
original transaction outcome is understood.

## Async ORM behavior

- Await database methods such as `execute`, `scalars`, `scalar`, `flush`,
  `commit`, `refresh` and `delete`.
- Avoid implicit lazy loading in async paths. Use `selectinload`, `joinedload`,
  explicit queries or projections for attributes needed during response
  serialization; otherwise a lazy database access can raise `MissingGreenlet`.
- Do not run multiple operations concurrently on the same `AsyncSession`. If
  parallel operations are necessary, give each independent operation its own
  session and transaction, then combine results deliberately.
- Check ORM state after rollback/commit. The async session factory currently
  uses `expire_on_commit=False`, but refresh/re-query when correctness requires
  current database values.
- Do not use `AsyncSession.run_sync` to wrap an entire synchronous service as a
  substitute for a native async implementation. Keep genuinely synchronous
  workflows on `Session`, or migrate the query/service path to async explicitly.

## Tenant ownership

Tenant identity must originate from trusted authenticated context. Filter
Tenant-owned data by tenant ID in queries and writes. Avoid trusting a tenant ID
supplied by the client.

For async services, reject an explicit tenant ID that conflicts with the
session's existing `db.info["tenant_id"]`. Use
`resolve_async_tenant_id()` from
`app.repositories.async_tenant_scoped_repository` in async tenant-scoped
repositories/services where applicable. Do not overwrite a previously bound
trusted tenant silently.

For child resources, use a composite database constraint/reference to ensure
the child tenant matches its parent tenant where that model supports it.
Examples include tenant-scoped ticket comments/attachments/history and feedback
history. A UUID alone must never grant access.

Cross-tenant reporting or platform operations must be explicitly guarded by
trusted platform-admin claims, target only authorized data, and document the
reason tenant filtering is bypassed. Do not make a generic tenant-bypass method
available to ordinary tenant roles.

## Migration workflow

Run from `backend/`:

```bash
uv run alembic current
uv run alembic heads
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "describe schema change"
```

Autogeneration is only a draft. Review the migration manually and confirm:

- Correct `down_revision` and a single intended head unless a merge migration
  is deliberate.
- Existing data can be migrated safely.
- Constraints, indexes, uniqueness and nullability are correct.
- Defaults and PostgreSQL enum changes are handled safely.
- Upgrade and downgrade paths are coherent.
- Tenant-owned rows are backfilled and constrained without cross-tenant
  parent/child links.
- The migration runs against both a clean database and an existing database.

Do not edit an already applied migration without a coordinated migration-history
repair. Sync and async code share one migration history; do not create duplicate
schema revisions based only on session type.

## Indexes and query performance

Add indexes to support measured filters and joins, not speculative ones.
Consider compound indexes for tenant-scoped query patterns. Use
`EXPLAIN (ANALYZE, BUFFERS)` against representative synthetic data and check
index selectivity before adding complex indexes. Large reporting and analytics
work should avoid unbounded scans and use the project's aggregation/worker
patterns.

## Data lifecycle and privacy

Define ownership, retention, deletion, audit and backup expectations for every
new table. PII and uploaded files require explicit access controls, retention
policy and protection at rest/in transit. Database backups do not automatically
include bytes held in the separate file-storage volume.

## Testing

Integration tests need a dedicated PostgreSQL test database and pgvector
extension. Apply migrations before tests. The current test setup creates both
sync and async SQLAlchemy engines from `TEST_DATABASE_URL` and overrides both
`get_db()` and `get_async_db()` for API tests. Test tenant isolation across reads,
inserts, updates, deletes and relationship traversal; verify foreign-key/unique
constraints; and validate rollback and async failure paths for multi-step
operations.
