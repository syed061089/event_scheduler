# High-Level Architecture — Event Scheduling Backend

Date: 2026-06-12

This document describes the high-level architecture for the Event Scheduling backend (calendar-like) built with Django REST Framework and MySQL. It focuses on components, responsibilities, data flows, deployment and scaling patterns, availability, and operational considerations.

## Goals

- Provide a scalable, reliable API for event creation, editing, deletion, listing, invitations, and recurrence handling.
- Keep reads (calendar queries) fast and predictable while supporting complex recurrence semantics and occurrence overrides.
- Ensure correct timezone and DST handling.
- Support asynchronous background work for precomputing occurrences and notifications.

## Component overview

- API Layer (Django + Django REST Framework)
  - Handles authentication & authorization (JWT/OAuth2)
  - Validates requests, enforces business rules, coordinates DB writes and background tasks
  - Exposes REST endpoints for events, occurrences, invitations, participants

- Primary Data Store (MySQL)
  - Stores master events, recurrence rules, exceptions, participants/invitations, and optionally precomputed occurrences
  - Use InnoDB with UTC-born datetimes and IANA timezone strings for events
  - Read replicas for scaling read traffic

- Cache / Broker (Redis)
  - Short-term caching of user calendar views and generated occurrences
  - Redis used as Celery broker and for distributed locks

- Background Workers (Celery)
  - Precompute event occurrences in a sliding window (e.g., 3–12 months)
  - Send notifications and emails
  - Recompute occurrences after edits that affect recurring series

- Message Bus (optional, e.g., Kafka)
  - For high throughput event changes, cross-service notifications, or audit/event-sourcing

- Sync Adapters (optional)
  - Connectors to Google Calendar, Microsoft 365 for two-way sync

- Monitoring & Observability
  - Metrics: latency, request rates, cache hit ratio, task durations, DB query durations
  - Tracing (OpenTelemetry), centralized logs (ELK/EFK), alerting

## Logical data flows

1) Create event (single or recurring)
- Client -> API: POST /api/events (includes recurrence rule optionally)
- API -> DB: create Event & RecurrenceRule rows inside a transaction
- API -> Celery: enqueue occurrence-precompute task for this event
- Celery -> DB: write EventOccurrence rows for the chosen sliding window
- Notifications to participants are queued and sent asynchronously

2) Read calendar range
- Client -> API: GET /api/events?start=...&end=...
- API -> Cache: check cached view for user+range
- If cache hit: return cached occurrences
- If cache miss: API queries EventOccurrence table for the range and expands any recurring events outside precompute window using dateutil.rrule, applies exceptions, merges results and stores cached view

3) Edit occurrence / series
- Client -> API: PATCH/PUT/DELETE with scope (single|future|all)
- API applies change transactionally:
  - single: create EventException and update EventOccurrence if exists
  - future: split series into two events (update old recurrence UNTIL and create new Event+RecurrenceRule)
  - all: update RecurrenceRule on master event
- API enqueues recompute task for the event(s)
- Celery recomputes affected occurrence rows and updates cache

## Deployment topology (reference)

- API layer (Django + Gunicorn/ASGI)
  - Multiple replicas behind a load balancer (ALB/NGINX)
  - Autoscaling by CPU/RPS

- MySQL primary + read replicas
  - Primary for writes and transactional changes
  - Read replicas for heavy read queries (calendar queries use replicas but ensure read-after-write consistency when necessary by reading primary for recently-changed entities or invalidating caches)
  - Optionally use partitioning on `EventOccurrence` by time range

- Redis cluster
  - For caching, Celery broker and distributed locks

- Celery worker pool
  - Separate worker queues for CPU-heavy recurrence expansion and for I/O heavy notification sending

- Object store (S3-compatible)
  - If storing attachments or ICS exports

- Monitoring & tracing stack
  - Prometheus + Grafana, OpenTelemetry traces, ELK/EFK logs

## Scaling patterns & strategies

1) Reads (hot path - calendar queries)
- Hybrid recurrence strategy: keep a sliding precomputed window (3–12 months) in `EventOccurrence` table for fast queries
- Cache rendered calendar views (user+range) for short TTLs (1–5 minutes)
- Use read replicas or a read-optimized store for extremely large workloads
- Partition occurrence storage by time ranges if the `EventOccurrence` table grows very large

2) Writes (event create/modify)
- Writes go to primary DB and enqueue background recompute tasks
- Expect writes to be lower QPS than reads; CPU-heavy recurrence computations handled asynchronously by Celery workers

3) Background compute
- Worker autoscaling based on queue length and task runtime
- Use batching for generating occurrences for many series at once

4) Data sizing & retention
- Keep precomputed occurrences for sliding window only; archive older occurrences to a cheaper store or keep limited history
- Enforce retention policy for deleted events and logs

## Availability and reliability

- Use multi-AZ DB deployment and replicas
- Health checks & graceful shutdown for API workers
- Retries and idempotency for Celery tasks (idempotent recompute tasks keyed by event id + window)
- Circuit-breakers for downstream systems (email, external calendar APIs)

## Security considerations

- Authentication: OAuth2 or JWT with short-lived access tokens and refresh tokens
- Authorization: organizer-only edits; participants limited to certain actions; RBAC for admin operations
- Input validation: validate RRULEs and cap requested expansion ranges to prevent resource exhaustion
- Rate-limiting: protect expensive endpoints (expansion & preview)
- Data privacy: encrypt sensitive fields at rest if necessary, TLS everywhere

## Observability & runbooks

- Metrics to track:
  - API latency (p95/p99), request rates (RPS)
  - Task durations and queue length for Celery
  - DB slow queries and locks
  - Cache hit ratio
  - Error rates and 5xx responses
- Alerts:
  - High task queue length for precompute
  - DB primary replication lag
  - Elevated error rates on create/update endpoints
- Runbooks:
  - How to recover from failed precompute tasks
  - How to handle DB replication lag causing stale reads

## Technology mapping (example cloud)

- API: Django + DRF running in containers (ECS/EKS/GKE)
- Load balancing: ALB / Cloud Load Balancer
- MySQL: RDS / Cloud SQL with primary + read replicas
- Redis: Managed Redis (ElastiCache) or self-managed clustered Redis
- Workers: Celery on containers or worker instances
- Message bus: Kafka (if needed for high throughput)
- Storage: S3 for attachments and ICS exports

## Sequence diagrams (textual)

Create event (recurring):
Client -> API: POST /api/events
API -> DB: begin transaction; INSERT event & recurrence; commit
API -> Redis: invalidate user cache
API -> Celery: enqueue precompute(event_id, window=12 months)
Celery -> DB: bulk INSERT EventOccurrence rows
Celery -> NotificationSystem: send invites (async)

Read calendar for user:
Client -> API: GET /api/events?start&end
API -> Cache: GET user:view:start:end
cache miss -> API -> DB: SELECT from EventOccurrence + lookup recurring events outside window -> generate occurrences if needed -> apply exceptions -> cache result -> return

Edit single occurrence:
Client -> API: PATCH /api/events/{id}?scope=single&occurrence_start
API -> DB: create EventException row in transaction; update EventOccurrence if present
API -> Celery: enqueue recompute for event & affected window
Celery -> DB: update occurrences and invalidate caches

## Notes on timezones & DST

- Store event start/end in UTC in DB, and store the event's IANA timezone string (e.g., "America/Los_Angeles")
- Always expand recurrence in the event's timezone then convert to UTC for storage and comparisons. This keeps local-time semantics correct across DST transitions.
- Use Python zoneinfo (stdlib) on Python 3.9+ or `pytz` for earlier versions. Use `dateutil.rrule` for recurrence expansion.

## Operational tips

- Make recurrence expansion functions thoroughly tested with DST and edge-case calendars (monthly/last-day rules)
- Provide a `recurrence_preview` endpoint to allow clients to preview generated occurrences before saving
- Enforce limits on maximum expanded occurrences per request to avoid abuse
- Document client-side expectations (clients should cache and render times in local timezone) and provide helper utilities for local-time conversion

---

Saved file path: `d:\event_management\docs\high_level_architecture.md`
