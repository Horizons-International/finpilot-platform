# FinPilot architecture

## 1. System overview

FinPilot is a backend-first REST platform. The canonical Python application is in
`backend/app/`; it uses FastAPI, Pydantic, SQLAlchemy 2, PostgreSQL and Alembic.
pgvector supports vector-backed retrieval. The API is deployed behind HAProxy in
the development Compose topology, alongside separately supervised worker
processes.

The application now uses a **hybrid, async-first request architecture**. A
large and growing share of database-backed API paths use native SQLAlchemy
`AsyncSession` access. Synchronous sessions and services remain for workflows
that still have a deliberate blocking boundary, including existing workers and
selected storage/export operations. This is an intentional migration strategy,
not a claim that every endpoint or service is asynchronous.

## 2. Logical request and persistence paths

```text
HTTP client
    |
    v
HAProxy
    |
    v
FastAPI application
    |
    +-- Middleware: request/security controls, request IDs, tenant context
    |
    +-- Async route (preferred for async database workflows)
    |       |
    |       +-- async authentication / dependencies
    |       +-- get_async_db -> AsyncSession
    |       +-- async service -> async repository
    |       +-- await database / async provider I/O
    |
    +-- Synchronous route (retained where justified)
            |
            +-- sync dependencies
            +-- get_db -> Session
            +-- sync service -> sync repository / blocking adapter
                    |
                    v
                PostgreSQL
```

Both persistence paths use the same PostgreSQL database and SQLAlchemy model
metadata. The route's execution style must match the session and service stack
it calls. Declaring a route `async def` does not make synchronous database or
network calls non-blocking.

Business services coordinate domain rules, tenant authorization, orchestration
and transaction boundaries. Repositories encapsulate query/persistence work.
API handlers should remain thin and should not become a second implementation
of business logic.

## 3. Repository layout

| Path | Responsibility |
|---|---|
| `backend/app/api/` | FastAPI routers and HTTP boundary |
| `backend/app/core/` | Configuration, both database engines, dependencies and security |
| `backend/app/middleware/` | Cross-cutting request processing and controls |
| `backend/app/models/` | SQLAlchemy domain models |
| `backend/app/repositories/` | Synchronous and asynchronous persistence abstractions |
| `backend/app/schemas/` | Pydantic contracts |
| `backend/app/services/` | Synchronous and asynchronous business services/orchestration |
| `backend/app/ai/`, `backend/app/ocr/`, `backend/app/extraction/` | Provider integrations and AI/document workflows |
| `backend/app/analytics/` | Analytics models, repositories, services and aggregation support |
| `backend/app/jobs/` | Separately executable background jobs |
| `backend/alembic/` | Migration environment and version history |
| `backend/tests/` | Unit and PostgreSQL integration tests |
| `docker/` | Development Dockerfile, Compose, HAProxy and monitoring config |
| `deploy/` | Environment templates, release Compose and deployment scripts |
| `docs/` | Feature, engineering and operational documentation |
| `performance/` | Locust workloads, DB benchmark and runtime capture scripts |
| `security-testing/` | Security test planning, scripts and finding templates |
| `scripts/disaster_recovery/` | Backup, restore-test and history utilities |

Several root-level folders (`api/`, `core/`, `database/`, `models/`,
`repositories/`, `schemas/`, `services/`, `utils/`, etc.) are empty README
placeholders. They are not Python packages used by the backend.

## 4. Async-first database access and deliberate sync boundaries

`backend/app/core/database.py` defines two engines and session factories:

- `engine` / `SessionLocal` / `get_db()` provide synchronous `Session` access.
- `async_engine` / `AsyncSessionLocal` / `get_async_db()` provide native
  asynchronous `AsyncSession` access.

The reusable async dependency factories are in
`backend/app/core/async_dependencies.py` and feature-specific dependency modules.
They inject the request-scoped `AsyncSession` into async services and repositories.
The synchronous factories in `backend/app/core/dependencies.py` remain for
services that still require the synchronous contract.

Prefer the async path for new request-facing database work when the entire path
can remain asynchronous: route, dependencies, service, repository and database
calls. Examples of migrated areas include AI assistant orchestration and usage
records, OCR/document extraction, partner onboarding writes, sandbox,
implementation workspace and several analytics, risk, reporting and
administration workflows. The exact route implementation and current OpenAPI
schema remain authoritative for each endpoint.

Keep a synchronous path where it is simpler and safer for an inherently
blocking boundary, or where it is an established worker/script contract that is
not part of the async request path. Examples visible in the current code include
selected report-export generation/download and local-file download handlers;
the report, SLA, analytics and webhook worker processes also retain their own
session lifecycle. Do not migrate code solely to make its name start with
`async_`.

Important boundaries:

- Never execute synchronous SQLAlchemy queries directly inside an `async def`
  handler or async service. Use `AsyncSession` and async repositories, or keep
  the endpoint deliberately synchronous.
- Do not run a synchronous storage or provider SDK call directly on the event
  loop. Where the existing adapter must remain synchronous, isolate the blocking
  operation with `starlette.concurrency.run_in_threadpool` as the async service
  implementations do.
- Do not wrap an entire legacy database service in `AsyncSession.run_sync` as a
  substitute for a native async service/repository. `run_sync` is a narrow
  SQLAlchemy bridge, not a migration strategy for application services.
- Do not share one `AsyncSession` between concurrent tasks (including calls
  launched with `asyncio.gather`). Use independent sessions for independent
  concurrent units of work, or serialize operations on the request session.
- Eager-load ORM relationships needed for serialization. Accidental lazy loads
  after an async query can trigger `MissingGreenlet` because attribute access
  cannot implicitly await database I/O.
- Treat a background job as a separate unit of work. It must create and close
  its own session; it must not retain a request-scoped session after the request
  ends.

See [Async database access](../backend/docs/async-database-access.md),
[Database Standards](DatabaseStandards.md) and the
[connection-pool guide](../backend/docs/database-connection-pools.md) for the
implementation rules and operational details.

## 5. Tenancy and authorization

Business data is partitioned by tenant. The authenticated user and trusted
request/session context supply tenant identity; repositories and services must
scope reads and writes to that tenant. A caller must not be trusted to choose an
arbitrary tenant by submitting an ID in the request.

Async services should validate any tenant already bound to `AsyncSession.info`
before assigning another tenant. The shared
`resolve_async_tenant_id()` helper in
`backend/app/repositories/async_tenant_scoped_repository.py` rejects conflicting
session and explicit tenant IDs. Apply the same invariant in async services that
bind tenant context directly.

Some platform-level operations intentionally inspect more than one tenant.
Those paths require trusted platform-admin context and should use explicit,
documented tenant-filter bypasses with a reason and narrowly scoped target data.
A business role label alone must not grant cross-tenant access.

Review nested resources and write operations as well as list endpoints:
customer documents, verification records, tasks, feedback history, ticket
attachments and similar child records must not be reachable by knowing a UUID
from another tenant. Where appropriate, composite foreign keys enforce
parent/child tenant consistency in the database.

See [Database Standards](DatabaseStandards.md) and
[Known Limitations](KNOWN_LIMITATIONS.md).

## 6. Persistence and migrations

PostgreSQL is the authoritative relational store. Both session factories use the
same schema and Alembic migration history. Schema changes must be applied once
through Alembic; do not create separate sync-only or async-only schemas.

Run migrations with `uv run alembic upgrade head` from `backend/` or through
the Docker backend container. The migration history includes pgvector extension
usage; the PostgreSQL server must have the extension installed. Review
newly-autogenerated migrations manually and inspect the head graph before
merging.

## 7. Provider adapters and AI orchestration

AI, OCR, extraction, verification, communication and storage behavior is
abstracted behind provider/service boundaries. The example environment chooses
mock providers for several integrations. Mock mode enables local feature
exploration but is not evidence that an external provider has been configured
and acceptance-tested.

Async provider clients should be awaited directly. If a selected SDK exposes
only a synchronous API, keep the blocking call out of the event loop and apply
provider-specific timeouts, concurrency limits and error handling. AI usage
metering should reserve subscription quota before a billable provider request;
usage telemetry should not meter the same request a second time.

## 8. Background processing

The Compose configuration defines separate worker services for:

- `app.jobs.sla_monitor`
- `app.jobs.analytics_aggregator`
- `app.jobs.report_export_worker`
- `app.jobs.webhook_delivery_worker`

These workers currently retain their own synchronous session lifecycle. The API
request path should not run long-running report or scheduled work synchronously
when a background processing path is defined. Operations teams need worker
health monitoring, supervision, failure/retry alerts and duplicate-execution
safeguards.

## 9. Local runtime topology

The default development Compose file includes three backend API containers and
HAProxy, PostgreSQL using `pgvector/pgvector:pg17`, pgAdmin, four worker services,
Prometheus and Blackbox Exporter. HAProxy exposes the primary local API on port
8000; PostgreSQL is bound to host port 5433; metrics/admin services have separate
local ports.

Each API process can use both database pools. Pool sizes are per process, not
cluster-wide. Multiple API containers on a single developer host do not provide
host-level availability. Production topology must provide independent failure
domains and a database/storage resilience strategy.

## 10. API composition

The router imports and include operations are centralized in
`backend/app/main.py`. The API is versioned under `/api/v1`. FastAPI generates:

- `/docs` — Swagger UI.
- `/redoc` — ReDoc.
- `/openapi.json` — machine-readable OpenAPI schema.

For endpoint truth, inspect the running version's OpenAPI schema and
implementation, not an old exported spec or static README table.

## 11. Design review questions

When adding a feature, verify:

1. Which tenant owns the resource and how trusted tenant context is established?
2. Which roles may read, create, change, delete or approve it?
3. Does the route's sync/async declaration match every dependency and service it calls?
4. Are database, storage and provider I/O awaited or safely isolated from the event loop?
5. Does each request/job own its session, and are sessions kept out of concurrent tasks?
6. Are relationships loaded before serialization to avoid implicit lazy I/O?
7. Do transactions avoid partial writes or remaining open across slow external calls?
8. Do tests cover success, invalid input, unauthorized access, cross-tenant access,
   provider failures and quota exhaustion where relevant?
9. Is long-running work handed to a worker with idempotency/retry behavior?
10. Are pool capacity, runtime load and external side effects observable?
