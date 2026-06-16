# Detailed Design — Key Topics

Date: 2026-06-12

This document expands the major design topics requested: Database design/schema, Recurring event handling strategy, API design approach, Scalability considerations, and Edge cases & tradeoffs. Each section has explanation, concrete examples (ORM/SQL, request/response samples), and implementation notes.

---

## 1) Database design / schema

Goals
- Efficient reads for calendar ranges
- Minimal duplication for recurring series while supporting overrides
- Clear, indexable fields for common queries (by user, date range)

Core tables (concise):

- `auth_user` (Django built-in or custom User)

- `events_event` (master event)
  - id PK
  - organizer_id FK -> auth_user.id
  - title, description, location
  - start_time_utc DATETIME NOT NULL
  - end_time_utc DATETIME NOT NULL
  - timezone VARCHAR(64) -- IANA tz (e.g. "America/Los_Angeles")
  - is_recurring BOOL
  - status ENUM('active','cancelled','deleted')
  - created_at, updated_at

- `events_recurrencerule`
  - id PK
  - event_id FK -> events_event.id (unique)
  - rrule TEXT (RFC5545 string)
  - dtstart DATETIME -- start used for expansion (local time or with tz)
  - until DATETIME NULL
  - count INT NULL
  - exdates JSON NULL -- list of excluded datetimes (UTC strings)

- `events_eventexception`
  - id PK
  - event_id FK
  - original_start_utc DATETIME -- which occurrence this refers to
  - is_deleted BOOL
  - overridden_start_utc DATETIME NULL
  - overridden_end_utc DATETIME NULL
  - overridden_title VARCHAR NULL
  - overridden_description TEXT NULL
  - meta JSON (participant deltas etc.)
  - created_by FK
  - created_at
  - INDEX (event_id, original_start_utc)

- `events_eventparticipant`
  - id PK
  - event_id FK
  - user_id FK NULL (nullable for email-invitees)
  - email VARCHAR NULL
  - status ENUM('invited','accepted','rejected','tentative')
  - role ENUM('attendee','optional')
  - invited_by FK
  - responded_at DATETIME NULL
  - INDEX (user_id)

- `events_eventoccurrence` (precomputed occurrences)
  - id PK
  - event_id FK
  - start_utc DATETIME
  - end_utc DATETIME
  - is_exception BOOL
  - original_start_utc DATETIME NULL (if this occurrence is an override)
  - recurrence_index INT NULL
  - created_at DATETIME
  - INDEX (start_utc), INDEX (event_id, start_utc)

Example Django ORM models (excerpt)

```python
class Event(models.Model):
    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, ...)
    title = models.CharField(max_length=255)
    start_time_utc = models.DateTimeField()
    end_time_utc = models.DateTimeField()
    timezone = models.CharField(max_length=64)
    is_recurring = models.BooleanField(default=False)

class RecurrenceRule(models.Model):
    event = models.OneToOneField(Event, related_name='recurrence')
    rrule = models.TextField()
    dtstart = models.DateTimeField()
    until = models.DateTimeField(null=True, blank=True)
    exdates = models.JSONField(default=list)

class EventException(models.Model):
    event = models.ForeignKey(Event, related_name='exceptions')
    original_start_utc = models.DateTimeField()
    is_deleted = models.BooleanField(default=False)
    overridden_start_utc = models.DateTimeField(null=True, blank=True)

class EventOccurrence(models.Model):
    event = models.ForeignKey(Event, related_name='occurrences')
    start_utc = models.DateTimeField(db_index=True)
    end_utc = models.DateTimeField()
    is_exception = models.BooleanField(default=False)
```

Notes & indexing recommendations
- Index `EventOccurrence.start_utc` for fast range queries.
- Index `(event.organizer, event.start_time_utc)` and `EventParticipant.user_id`.
- Consider partitioning `EventOccurrence` by date (monthly) if occurrences grow large.
- Store all datetimes in UTC. Keep event original timezone for rendering/expansion.

Retention & archival
- Keep precomputed occurrences only for a sliding window (e.g., 12 months). Archive or delete older occurrences periodically.
- Keep master series and exceptions for history/audit.

---

## 2) Recurring event handling strategy

Overview
- Represent recurring rules using RFC5545 RRULE strings (store raw `rrule`), plus `dtstart` and optional `until`/`count`.
- Use two mechanisms for occurrence generation:
  - Precompute occurrences into `EventOccurrence` for a sliding window (e.g., 3–12 months).
  - Expand RRULE on-the-fly for ranges outside the precompute window.
- Use `EventException` rows to represent overrides (single occurrence edits or deletions).

Why hybrid precompute
- Most calendar reads are for near-term ranges (days/weeks/months). Precomputing gives O(1) read retrieval.
- On-the-fly keeps storage bounded and supports arbitrary queries beyond window.

How to store exceptions & overrides
- For a modified single occurrence, create an `EventException` row linking to `original_start_utc`.
  - If deleted: set `is_deleted=True`.
  - If modified: store overridden fields and optionally participant deltas in `meta`.
- For edits that apply to *future* occurrences, split the series:
  - Update old `RecurrenceRule.until` to the date before effective_from.
  - Create a new `Event` + `RecurrenceRule` starting at effective_from with the modified settings.
  - Copy participants or apply migration rules.

Recurrence expansion algorithm (pseudocode)

- Input: event, start_range, end_range
- If occurrences precomputed for the range: read from `EventOccurrence`
- Else: parse `rrule` using `dateutil.rrule` (or a RFC5545 library) with `dtstart` in event.timezone
  - generate occurrences between start_range and end_range (in local tz), convert to UTC
- Apply exceptions: for each occurrence's original start UTC, if `EventException.is_deleted` skip, if override apply fields from exception
- Merge single-instance events with recurring occurrence list

Example RRULE strings
- Daily: `FREQ=DAILY;INTERVAL=1`
- Weekly on Monday at 10 AM: `FREQ=WEEKLY;BYDAY=MO;INTERVAL=1`
- Every 2 weeks on Tuesday: `FREQ=WEEKLY;INTERVAL=2;BYDAY=TU`
- Monthly on 15th: `FREQ=MONTHLY;BYMONTHDAY=15`

Example: create recurring event payload (POST /api/events)

```json
{
  "title": "Team Sync",
  "timezone": "America/Los_Angeles",
  "start_time_utc": "2026-06-14T17:00:00Z",  
  "end_time_utc": "2026-06-14T18:00:00Z",
  "is_recurring": true,
  "recurrence": {
    "rrule": "FREQ=WEEKLY;BYDAY=MO;INTERVAL=1",
    "dtstart": "2026-06-14T10:00:00"
  }
}
```

Handling DST
- Expand recurrences in the event's IANA timezone, then convert to UTC. This preserves the intended local time across DST transitions (e.g., always 9:00 local).

Editing rules
- Single occurrence: create `EventException` referencing `original_start_utc`.
- All future: split series at `effective_from` (create new Event and RecurrenceRule).
- Entire series: update `RecurrenceRule` on the master event and invalidate precomputed occurrences.

---

## 3) API design approach

Principles
- RESTful resources with clear scope semantics.
- `scope` query parameter on PATCH/PUT/DELETE to disambiguate edits: `single`, `future`, `all`.
- Flattened occurrence responses for calendar endpoints (server returns occurrences rather than series for list views).

Core endpoints (examples)

- POST /api/events/
  - Create a single or recurring event. Body may include `recurrence` object.

- GET /api/events/?start=&end=&tz=
  - Returns flattened occurrences for the user (includes single-instance events and expanded recurring occurrences).
  - Query params: `start` and `end` in ISO format, `tz` (IANA) for local rendering preference.

- PATCH /api/events/{id}/?scope=single&occurrence_start={iso}
  - Modify a single occurrence by creating an `EventException`.

- PUT /api/events/{id}/?scope=future&effective_from={iso}
  - Modify all future occurrences: splits series and creates new Event.

- POST /api/events/{id}/invitations/
  - Bulk invite participants: body contains list of user ids and/or emails.

- POST /api/participants/recurrence_preview/
  - Accepts `rrule`, `dtstart`, `timezone`, optional `max` and returns preview list of occurrences.

Response shapes (occurrence)

```json
{
  "id": "occurrence-uuid-or-composite",
  "master_event_id": 123,
  "title": "Team Sync",
  "start_utc": "2026-06-21T17:00:00Z",
  "end_utc": "2026-06-21T18:00:00Z",
  "start_local": "2026-06-21T10:00:00",
  "timezone": "America/Los_Angeles",
  "is_exception": false
}
```

Behavioral examples
- Modify only one occurrence (PATCH with scope=single): API creates `EventException` and (if precomputed) updates `EventOccurrence`.
- Modify all future occurrences (PUT with scope=future): API splits the series into two events and returns both event IDs.

Validation & safety
- Cap preview/expansion responses (e.g., max 100 occurrences per request).
- Validate RRULE input to defend against overly-complex expressions.
- Use optimistic locking or ETag/`updated_at` concurrency checks for edits.

---

## 4) Scalability considerations

Focus areas
- Read-heavy patterns: calendar views are read-mostly and must be fast.
- Recurrence expansion is CPU-bound — avoid expanding long series on every read.
- Precompute and caching reduce CPU and DB pressure on read path.

Strategies

1) Precompute sliding window
- Precompute occurrences for next N months (e.g., 3–12 months) into `EventOccurrence` with scheduled Celery tasks.
- Keep sliding window updated by background worker jobs.

2) Caching
- Cache rendered calendar views per user+range+tz (e.g., Redis with TTL 60s–5m).
- Invalidate cache keys on writes affecting a user (organizer, participants) or use versioned keys: `calendar:v{n}:user:...` where `v` increments on changes.

3) DB & indexing
- Index `EventOccurrence.start_utc`, `Event.organizer`, `EventParticipant.user_id`.
- Consider partitioning `EventOccurrence` by date range (monthly/yearly) when table grows large.
- Use read replicas for high read throughput.

4) Batching & worker scaling
- Provide a `precompute_occurrences_batch` task to process many event ids in one worker run (reduces per-task overhead).
- Autoscale workers based on Celery/Redis queue length and task durations.

5) Rate limiting & guardrails
- Protect preview and expansion endpoints with rate limits and server-side caps to avoid denial-of-service by heavy RRULEs.

6) Multi-tenant & sharding
- If users volume grows very large, shard by organizer or tenant ID. Keep date-range queries local to shards where possible.

Operational considerations
- Backup strategy for MySQL and periodic export of critical tables.
- Monitoring: Celery queue length, task latency, DB slow queries, cache hit ratio.

---

## 5) Edge cases and tradeoffs

This section lists important corner-cases, recommended handling, and tradeoffs.

DST and timezones
- Problem: local time semantics must be preserved across DST transitions.
- Solution: store event timezone (IANA), expand recurrences in local timezone and convert to UTC before storing or returning.
- Tradeoff: extra complexity in expansion code; must use robust timezone library (zoneinfo or pytz) and test DST boundary cases.

Infinite or very-long recurrences
- Problem: RRULEs with no `COUNT` or `UNTIL` produce infinite series.
- Solution: always cap expansion to requested range or to precompute window. Reject preview requests that would generate more than X occurrences.

Editing future occurrences (split complexity)
- Problem: splitting a series (future edits) creates two events and causes duplication in db/notifications.
- Solution: use split approach; clearly return both old/new event IDs to client and document behavior for invite migration.
- Tradeoff: increases number of `Event` rows and code complexity; but preserves historical occurrences which is usually desired.

Participant responses scope
- Problem: should accepts/rejects apply to series or per-occurrence?
- Option A: responses apply to whole series by default; per-occurrence response supported via `EventException` or `OccurrenceParticipantResponse`.
- Tradeoff: per-occurrence responses complicate schema; choose based on product needs.

Precompute vs on-the-fly
- Precompute: faster reads, uses more storage and background CPU; must maintain window.
- On-the-fly: simpler, less storage, but high CPU on reads; can be acceptable for low-scale or prototypes.
- Hybrid recommended: precompute near-term window + on-the-fly outside window.

Cache invalidation patterns
- Pattern deletion (redis keys `calendar:user:*`) is simple but can be slow at scale and requires direct Redis access.
- Versioned keys (per-user incrementing counter) are more robust and constant-time to invalidate but require maintaining user version counters.

Concurrency & race conditions
- Use DB transactions for split operations and optimistic locking (updated_at checks) for concurrent updates.
- Return 409 on edit conflicts with helpful payload for client to refresh.

Privacy & security
- Validate participant emails and limit who can invite others (RBAC).
- Rate-limit expansion and preview endpoints.

---

## Conclusion

This document provides a practical, implementation-focused expansion of the design topics. The repository contains a working scaffold and example implementations for many of the pieces discussed. For production readiness, focus on testing (DST, recurrence edge cases), load testing calendar queries, and operational runbooks.

Saved file path: `d:\event_management\docs\detailed_design_topics.md`
