# Application Architecture Overview — Event Scheduling Backend

Date: 2026-06-12

This document provides a compact architecture diagram and flow descriptions for the Event Scheduling backend (Django + DRF + MySQL + Redis + Celery). It is intended as an overview for developers and architects to quickly understand components, responsibilities and typical request flows.

## Components (brief)

- API Layer: Django + Django REST Framework
  - Exposes REST endpoints for events, occurrences, invitations, participants
  - Handles auth/authorization, request validation and business orchestration
- Primary Data Store: MySQL (InnoDB)
  - Stores `Event`, `RecurrenceRule`, `EventException`, `EventOccurrence`, `EventParticipant`
  - Datetimes stored in UTC; IANA tz strings stored for events
- Cache & Broker: Redis
  - Cache for calendar views and optional session/caching
  - Celery broker for background task execution (precompute, notifications)
- Background Workers: Celery
  - Precompute recurring event occurrences into `EventOccurrence` (sliding window)
  - Send notifications, emails and run background recomputations
- Monitoring: Prometheus metrics endpoint and counters
  - Basic metrics for precompute tasks exposed at `/metrics`
- Optional Sync Adapters: Google Calendar / Microsoft 365 connectors
  - For two-way sync or exporting ICS files

---

## Architecture Diagram (Mermaid)

```mermaid
flowchart LR
  subgraph Client
    C[User Client]
  end

  subgraph API
    A[API (Django + DRF)]
  end

  subgraph Data
    DB[MySQL]
    OCC[EventOccurrence]
  end

  subgraph Infra
    R[Redis (Cache & Broker)]
    W[Workers (Celery)]
    M[Monitoring / Prometheus]
  end

  C -->|REST| A
  A -->|reads/writes| DB
  A -->|cache get/set| R
  A -->|enqueue jobs| R
  R -->|deliver| W
  W -->|read/write| DB
  W -->|invalidate cache| R
  A -->|metrics| M
  W -->|metrics| M
```

> If your toolchain supports Mermaid (docs site), this renders as a directed diagram. Otherwise the ASCII flows below convey the same structure.

---

## ASCII component flow

Client -> API (Django/DRF)
API -> MySQL (read/write master)
API -> Redis (cache lookup / write)
API -> Celery (enqueue background tasks via Redis)
Celery workers -> MySQL (precompute EventOccurrence / apply changes)
Celery workers -> Redis (invalidate cached calendar keys)
Prometheus scrapes API /metrics

---

## Typical request flows (detailed)

### 1) Create recurring event (fast path)

1. Client sends POST /api/events with event data + `recurrence` (RRULE) and participants.
2. API validates payload and writes `Event` and `RecurrenceRule` to MySQL (transactional).
3. API creates `EventParticipant` rows for invitees.
4. API enqueues `precompute_occurrences` (or batch) via Celery for a sliding window (e.g., 12 months).
5. API invalidates cached calendar views for organizer and participants.
6. Celery worker receives the job, expands RRULE (using dateutil/zoneinfo) and writes `EventOccurrence` rows in DB for precomputed window.
7. Celery sends notifications asynchronously (email/push) and updates metrics.

Sequence (simplified):
Client -> API: POST /api/events
API -> DB: INSERT Event + RecurrenceRule + EventParticipant
API -> Redis: ENQUEUE precompute task
API -> Redis: INVALIDATE calendar cache keys for affected users
Worker -> Redis: POLL task -> RUN precompute
Worker -> DB: BULK INSERT EventOccurrence rows
Worker -> Notifications (email)

### 2) Read calendar (user view)

1. Client GET /api/events?start=&end=&tz=...
2. API attempts cache lookup in Redis for key: calendar:{user}:{start}:{end}:{tz}
   - If cache HIT: return cached payload
   - If cache MISS:
     - API queries `EventOccurrence` table for occurrences in the requested range (fast path)
     - For recurring events beyond the precompute window, API expands RRULE on-the-fly and merges exceptions
     - Applies `EventException` overrides and participant visibility
     - API stores the rendered result into Redis with TTL (e.g., 60s)
     - Returns result to client

Sequence (simplified):
Client -> API: GET /api/events?range
API -> Redis: GET calendar:user:range
Redis HIT? -> YES -> API -> Client (cached JSON)
Redis HIT? -> NO -> API -> DB: SELECT EventOccurrence in range
API -> (if needed) RRULE expansion for out-of-window
API -> DB: apply exceptions -> assemble results
API -> Redis: SET calendar:user:range = results (TTL)
API -> Client: return results

### 3) Edit single occurrence

1. Client PATCH /api/events/{id}?scope=single&occurrence_start={dt}
2. API creates `EventException` referencing `original_start_utc` and stores overridden fields (or is_deleted=True)
3. If a precomputed `EventOccurrence` exists for that start, API deletes or updates it and enqueues a precompute task for the event to refresh the window
4. API invalidates calendar caches for organizer and participants

Sequence:
Client -> API: PATCH (scope=single)
API -> DB: INSERT EventException
API -> DB: DELETE/UPDATE EventOccurrence (if exists)
API -> Redis: ENQUEUE precompute; INVALIDATE caches
Worker -> DB: Recompute occurrences for sliding window (update EventOccurrence rows)

### 4) Edit all future occurrences (split series)

1. Client PUT /api/events/{id}?scope=future&effective_from={dt}
2. API validates effective boundary, updates original `RecurrenceRule.until` to end before `effective_from`, and creates new `Event` + `RecurrenceRule` starting at `effective_from` with new rule/attributes
3. Copy participants to new event (or selectively migrate)
4. Enqueue recompute tasks for both old and new series; invalidate caches

Sequence:
Client -> API: PUT (scope=future)
API -> DB: UPDATE old RecurrenceRule.until
API -> DB: INSERT new Event + RecurrenceRule
API -> DB: COPY participants
API -> Redis: ENQUEUE precompute for both events; INVALIDATE caches
Worker -> DB: recompute occurrences

---

## Data placement & retention

- Keep precomputed `EventOccurrence` rows for a sliding window (3–12 months). Older occurrences may be archived or deleted according to retention policy.
- Keep master `Event`/`RecurrenceRule` rows indefinitely (or until user/org retention rules).
- Keep `EventException` rows as the canonical source for per-occurrence changes.

---

## Operational notes

- Use read replicas for scaling heavy read workloads. For recently-modified entities, read from primary to avoid stale read-after-write problems (or invalidate cache on writes).
- Partition `EventOccurrence` by date (monthly/yearly) for very large datasets.
- Monitor precompute queue length and task duration; autoscale workers based on queue length.
- Protect endpoints that expand RRULEs with caps (max occurrences per request) to avoid heavy CPU usage.

---

## Endpoints (mapping)

- POST /api/events/  — create event (with `recurrence` optional)
- GET /api/events/?start=&end=&tz= — list flattened occurrences within range
- GET /api/events/{id}/ — get event master
- PATCH/PUT /api/events/{id}/?scope=single|future|all — edit occurrence/series
- POST /api/events/{id}/invitations/ — invite participants (bulk)
- POST /api/participants/recurrence_preview/ — preview RRULE expansion (non-persisted)
- POST /api/events/{id}/respond/ — invitee response (accept/reject/tentative)

---

Saved file path: `docs/architecture_overview.md`

If you want, I can also:
- Produce a PNG/SVG diagram (requires external tooling) or a rendered Mermaid preview.
- Produce an abbreviated one-page slide (markdown) for stakeholder review.
Which would you prefer next?