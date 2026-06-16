# Event Scheduling Backend Design

Date: 2026-06-12

This document describes a backend system for an Event Scheduling application (calendar-like) using Django REST Framework and MySQL. It covers architecture, database schema, recurrence handling strategy, API design, scalability considerations, edge cases, and tradeoffs. The design supports event CRUD, invitations, recurring events, modifications to occurrences or series, proper timezone handling, and scalable strategies.

---

## High-level summary

This design supports:
- Event CRUD (create/edit/delete/list)
- Invitations with accept/reject/tentative
- Recurring events with RRULE-like representation
- Editing single occurrences, all future occurrences, or entire series
- Correct timezone handling and DST-awareness
- Scalable query and precomputation strategies (hybrid approach)

Core components:
- Django REST Framework (API)
- MySQL (primary data store)
- Redis (cache & Celery broker)
- Celery (background tasks for precomputing occurrences and notifications)
- Optional message bus (Kafka) for high-throughput event ingestion or cross-service notifications

---

## 1) High-level architecture

Components and responsibilities:
- API layer (Django + DRF)
  - Authentication (JWT/OAuth2) and authorization
  - Request validation, business logic orchestration
- Persistence (MySQL)
  - Stores events, recurrence rules, exceptions/overrides, invitations, participants
  - Use InnoDB; datetimes in UTC; IANA tz names stored for display/expansion
- Cache (Redis)
  - Caching user's upcoming events lists, computed occurrences for common ranges
  - Locking for concurrent edits and de-duplication
- Background workers (Celery)
  - Precompute upcoming occurrences into `EventOccurrence` table (sliding window)
  - Send notifications and emails
  - Recompute occurrences after edits/splits/recurrence changes
- Timezone handling & recurrence generation
  - Use Python zoneinfo (stdlib) or pytz for versions before 3.9, and dateutil.rrule for recurrence expansion
- Sync adapters (optional)
  - Export/sync to Google/Outlook via calendar API integration
- Monitoring & Observability
  - Instrument request latencies, task durations, cache hit ratios

Sequence diagram (simplified):
- Client -> API: create event (with recurrence rule)
- API -> DB: persist master event + recurrence rule
- API -> Celery: enqueue precompute occurrences for near-term window
- Celery -> DB: write precomputed occurrences
- Client -> API: fetch events for date range -> API reads precomputed occurrences, merges with generated occurrences (if range outside precompute window) and exceptions

---

## 2) Database design / schema

Key tables (expressed as models conceptually). Use Django's `auth.User` for users; replace with custom user if needed.

Entities:
- User (Django)
- Event (master recurring series or single instance)
- RecurrenceRule (RRULE data for Event)
- EventException (overrides/deleted occurrences)
- EventParticipant / Invitation
- EventOccurrence (precomputed occurrences, optional)
- Audit/History (optional)

Relational schema (conceptual columns and indexes):

1) Event
- id (PK)
- organizer_id (FK -> auth_user.id)
- title (varchar)
- description (text)
- location (varchar, nullable)
- start_time_utc (datetime)  -- start of first occurrence stored in UTC
- end_time_utc (datetime)
- timezone (varchar) -- IANA tz string e.g., "America/Los_Angeles"
- is_recurring (bool)
- recurrence_rule_id (FK -> RecurrenceRule.id, nullable)
- created_at, updated_at
- status (enum: active, cancelled, deleted)

Indexes:
- (organizer_id, start_time_utc)
- (start_time_utc)

2) RecurrenceRule
- id (PK)
- event_id (FK -> Event.id, unique)
- rrule (text) -- serialized RRULE string (RFC5545), e.g., "FREQ=WEEKLY;BYDAY=MO;INTERVAL=1"
- dtstart (datetime) -- start used for rrule expansion (stored in UTC)
- until (datetime, nullable) -- optional cutoff
- count (int, nullable) -- number of occurrences
- exdates (text, JSON array) -- deleted occurrence datetimes (UTC) for quick reads

3) EventException (represents modified/deleted single occurrences)
- id (PK)
- event_id (FK -> Event.id) -- master series
- original_start_utc (datetime) -- which occurrence this refers to
- is_deleted (bool) -- if true, this occurrence is removed
- overridden_start_utc (datetime, nullable)
- overridden_end_utc (datetime, nullable)
- overridden_title / description / location / participants_changes (optional JSON)
- created_by, created_at

Index:
- (event_id, original_start_utc)

4) EventParticipant / Invitation
- id
- event_id (FK)
- user_id (FK)  -- invitee
- status (enum): invited, accepted, rejected, tentative
- invited_by (FK)
- responded_at (datetime, nullable)
- role (enum): attendee, optional, organizer_flag (organizer is stored on Event)

Indexes:
- (user_id, status, event_id)

5) EventOccurrence (precomputed occurrences) [optional/hybrid]
- id
- event_id
- start_utc
- end_utc
- is_exception (bool) -- if derived from an exception
- original_start_utc (nullable) -- maps to exception original
- recurrence_index (int) -- position in series
- created_at

Indexes:
- (start_utc)
- (event_id, start_utc)

Notes:
- Store datetimes in UTC in DB. Always store the event's original timezone string (IANA) for correct local rendering and for generating RRULEs (expanding in that timezone then converting to UTC).
- Use UTF-8 for text.

Example SQL snippets (conceptual):
- Event.recurrence stored separately to keep event rows small and queries fast.

---

## 3) Recurring event handling strategy

Goal: support common recurrence patterns and modifications to a single occurrence, future occurrences, or the entire series.

Representation:
- Use an RRULE-like representation (RFC5545). Store it verbatim in `RecurrenceRule.rrule`.
  - Example: "FREQ=WEEKLY;BYDAY=MO;INTERVAL=1"
- Store dtstart, optional UNTIL or COUNT.
- Also store EXDATE list for explicit deletes.
- Use python-dateutil (dateutil.rrule) or a robust RRULE library to expand rules.

Occurrence generation strategies (tradeoffs):
- On-the-fly computation:
  - Pros: minimal storage, always current
  - Cons: expensive for long ranges or many series
- Precompute & store future occurrences (hybrid recommended):
  - Precompute occurrences into `EventOccurrence` for a sliding window (e.g., next 12 months).
  - On read, consult `EventOccurrence` first. If client requests out-of-window range, expand on-the-fly.
  - Use Celery to precompute and refresh occurrences periodically and after edits.

Handling edits:
1) Edit single occurrence:
   - Create an EventException with original_start_utc referencing the occurrence to be changed.
   - Set is_deleted if the occurrence is cancelled.
   - Set overridden fields for modified start/end/participants.
   - If precomputed occurrence exists, update corresponding `EventOccurrence` to reflect exception or mark replaced.
2) Edit all future occurrences (from date D forward):
   - Approach: split the series at D.
     - Update original Event.recurrence_rule to have UNTIL = date of previous occurrence end.
     - Create a new Event (new series) starting at D with new recurrence rule and inherit properties, apply modifications.
     - Reassign participants/invitations as needed (either copy or logically link).
     - For invitations, notify participants of split and changes.
3) Edit entire series:
   - Update the recurrence rule on the master event (or replace RecurrenceRule).
   - Invalidate precomputed occurrences and enqueue recompute.
4) Delete a single occurrence:
   - Add the occurrence's datetime to `RecurrenceRule.exdates` or create EventException with is_deleted=True.
5) Delete entire series:
   - Mark Event.status=cancelled or deleted; optionally keep series for audit and notify participants.

Exceptions and overrides:
- Store exceptions in `EventException`; these can either be:
  - deletions (is_deleted = True), or
  - modifications (overridden_start_utc + fields).
- When fetching events for a range, the API must:
  1. Expand the series (using precomputed occurrences if possible) into occurrences within the range.
  2. Apply exceptions: remove occurrences that match exceptions marked deleted, and apply override data for modified occurrences.
  3. Merge single-instance events with recurring occurrences before returning.

Recurrence expansion pseudocode (simplified):
- Input: event (with recurrence), start_range, end_range
- If precomputed occurrences exist for this range:
  - read occurrences and apply exceptions/overrides
- Else:
  - generate occurrences using dateutil.rrule between start_range and end_range in event.timezone
  - convert generated datetimes to UTC for response
  - apply exceptions and overrides

Libraries:
- dateutil.rrule or icalendar parsing libraries
- For complex rules, prefer using RFC5545-compliant libraries

---

## 4) API design approach (DRF)

Principles:
- RESTful endpoints with clear scopes
- Query params for scope (date range, timezone)
- Support `scope` param for edits: scope=single|future|all (or provide query param `occurrence_start`)
- Pagination for listing
- Authentication: token-based (JWT) or OAuth2
- Input datetimes in ISO-8601 with timezone or in UTC + `timezone` field

Core endpoints (examples):

1) Events (master & non-recurring)
- GET /api/events/  -- list events visible to user (organizer OR participant)
  - Query params: start, end, tz (IANA), include_occurrences (bool, default true), page
  - Response: flattened list of occurrences (single-instance events + expanded occurrences with applied exceptions) OR return series objects with an occurrences sublist (configurable)
- POST /api/events/  -- create event or recurring series
  - Body fields:
    - title, description, location, timezone (IANA), start (ISO with tz or UTC), end, participants (list of user ids/emails), recurrence: { rrule: "FREQ=...", dtstart: "...", until: "..." } (optional)
- GET /api/events/{id}/  -- get event master (and optionally occurrences in range)
- PUT /api/events/{id}/  -- update entire series (or non-recurring event)
  - Query param: scope=all (default) or scope=future or scope=single
  - If scope=single, require `occurrence_start` (ISO) to identify which occurrence to modify
- PATCH /api/events/{id}/  -- partial update (same scope semantics)
- DELETE /api/events/{id}/  -- delete series or single occurrence
  - Query param: scope=all|future|single & if single provide occurrence_start

2) Occurrences (optional if you precompute or want explicit occurrence manipulation)
- GET /api/events/{id}/occurrences/?start=...&end=...
  - Returns list of occurrences with `occurrence_id` (could be synthetic or DB PK from EventOccurrence)
- POST /api/events/{id}/occurrences/{occurrence_start}/modify
  - Create an exception (single occurrence modification)
  - Body: fields to override (start, end, participants delta)

3) Invitations / Participants
- POST /api/events/{id}/invitations/  -- invite users (bulk)
- POST /api/events/{id}/respond/  -- for invitee to respond with { status: accepted|rejected|tentative, comment }
- GET /api/users/{user_id}/invitations/ -- list invites for user

4) Search / filtering
- GET /api/calendar/  -- calendar feed for a user
  - Query params: start, end, tz, include_recurring=true

Payload examples:

Create recurring event (POST /api/events/):
{
  "title": "Team Sync",
  "description": "Weekly sync",
  "location": "Zoom",
  "timezone": "America/Los_Angeles",
  "start": "2026-06-14T10:00:00-07:00",
  "end": "2026-06-14T11:00:00-07:00",
  "participants": [ { "user_id": 3 }, { "email": "alice@example.com" } ],
  "recurrence": {
    "rrule": "FREQ=WEEKLY;BYDAY=MO;INTERVAL=1",
    "dtstart": "2026-06-14T10:00:00-07:00",
    "until": "2027-06-14T00:00:00Z"
  }
}

Edit single occurrence (PATCH /api/events/{id}/?scope=single&occurrence_start=2026-06-21T10:00:00-07:00):
{
  "title": "Team Sync - delayed",
  "start": "2026-06-21T11:00:00-07:00",
  "end": "2026-06-21T12:00:00-07:00"
}

Edit all future occurrences (PUT /api/events/{id}/?scope=future&effective_from=2026-07-01T00:00:00Z):
- API handles split: original event is truncated; new event created for future with provided changes; return both series IDs.

Design notes:
- For edits with scope=future, server returns the two resulting events (old series limited, new series id).
- For concurrency, use optimistic locking (updated_at check) or DB transactions.

HTTP response shapes:
- Occurrence object returned to client should be canonical and include:
  - id (occurrence id or composite event_id + occurrence_start)
  - master_event_id
  - title, description, location
  - start_utc, end_utc
  - start_local, end_local (optional convenience with timezone)
  - timezone
  - is_recurring (bool), recurrence_rule (if requested)
  - is_exception, exception_id (if this occurrence is overridden)

---

## 5) Example Django models (simplified)

Note: these are illustrative; not a drop-in complete app. Use migrations and adjust constraints.

```python
# events/models.py
from django.db import models
from django.conf import settings

class Event(models.Model):
    STATUS_CHOICES = (('active','active'),('cancelled','cancelled'),('deleted','deleted'))
    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='organized_events')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=255, blank=True, null=True)
    start_time_utc = models.DateTimeField()
    end_time_utc = models.DateTimeField()
    timezone = models.CharField(max_length=64)  # IANA tz name
    is_recurring = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class RecurrenceRule(models.Model):
    event = models.OneToOneField(Event, on_delete=models.CASCADE, related_name='recurrence')
    rrule = models.TextField()   # RFC5545 RRULE textual form
    dtstart = models.DateTimeField()
    until = models.DateTimeField(null=True, blank=True)
    count = models.IntegerField(null=True, blank=True)
    exdates = models.JSONField(default=list, blank=True)  # list of UTC datetimes as strings

class EventException(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='exceptions')
    original_start_utc = models.DateTimeField()
    is_deleted = models.BooleanField(default=False)
    overridden_start_utc = models.DateTimeField(null=True, blank=True)
    overridden_end_utc = models.DateTimeField(null=True, blank=True)
    overridden_title = models.CharField(max_length=255, null=True, blank=True)
    overridden_description = models.TextField(null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)  # participants changes etc
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

class EventParticipant(models.Model):
    STATUS_CHOICES = (('invited','invited'),('accepted','accepted'),('rejected','rejected'),('tentative','tentative'))
    ROLE_CHOICES = (('attendee','attendee'),('optional','optional'))
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='participants')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    email = models.EmailField(null=True, blank=True)  # allow external invites
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='invited')
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default='attendee')
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class EventOccurrence(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='occurrences')
    start_utc = models.DateTimeField(db_index=True)
    end_utc = models.DateTimeField()
    is_exception = models.BooleanField(default=False)
    original_start_utc = models.DateTimeField(null=True, blank=True)
    recurrence_index = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

Implementation notes:
- Add DB indexes for frequent queries: `EventOccurrence.start_utc`, `(event_id, start_utc)`, `Event.organizer,start_time_utc`
- Use Django migrations and constraints.

---

## 6) Recurrence expansion algorithm (detailed)

When user requests events in [start_range, end_range]:
1. Query `EventOccurrence` for occurrences with start_utc between start_range and end_range for events the user is organizer/participant of.
2. Query for `Event` records that are recurring but whose occurrences might not be precomputed into the occurrence table (e.g., out of precompute window). For each, expand using `dateutil.rrule`:
   - Parse `RecurrenceRule.rrule` into parameters for dateutil.rrule.
   - Use dtstart in event.timezone to generate local occurrence datetimes, then convert to UTC.
   - Respect `exdates` and `EventException` records to omit or override occurrences.
3. Merge occurrences from DB + generated ones, deduplicate by original start datetime.
4. Apply `EventException` overrides by matching original_start_utc; if `is_deleted`, remove; if modified, replace fields.
5. Apply participant visibility/authorization filter.

Edge conditions:
- If recurrence COUNT/UNTIL or infinite: cap expansion to requested end_range.
- For monthly-by-day patterns, generate using appropriate BYDAY/BYMONTHDAY rules; dateutil supports most.

---

## 7) Scalability considerations

Short-term:
- Indexes for read-heavy patterns (organizer_id, start_time_utc, EventOccurrence.start_utc).
- Cache result sets per user & range with TTL (e.g., 1–5 minutes) to reduce expansion work.
- Precompute occurrences for N months ahead (configurable), maintain sliding window; precompute via Celery tasks.
- Horizontal scale API servers behind a load balancer.

Medium-term:
- Partition EventOccurrence table by time range (monthly/yearly partitions) or by organizer_id hash for huge datasets.
- Shard users across DB instances if multi-tenant or very large userbase.
- Use read replicas for heavy read traffic; write to primary only.
- Use message bus for asynchronous notifications and event-sourced changes.

Long-term:
- Move recurrence expansion into a dedicated microservice if CPU-bound.
- Store frequently accessed calendar views in specialized time-series store or ElasticSearch for complex queries.

Background jobs:
- Celery + Redis to generate occurrences for a sliding window (e.g., 3–12 months).
- On event create/update, schedule immediate recompute for that event.

Performance tips:
- Avoid expanding infinite series for wide ranges — cap to requested end_range.
- Batch generate occurrences for many series at once.
- Use connection pooling and prepared statements for DB.

---

## 8) Edge cases & tradeoffs

Edge cases:
- DST transitions:
  - Example: recurring 9:00 AM America/New_York; after DST shift, local time remains 9:00 but UTC offset changes. Expand in local tz, then convert to UTC.
  - Use tz-aware expansion via zoneinfo.
- Monthly by day vs by date:
  - "Monthly on 31st" vs "Last day of month" or "Third Tuesday" — ensure RRULE semantics meet product expectations.
- Infinite recurrence:
  - Never expand fully; always apply range limits.
- Large series modifications:
  - Splitting series creates duplication of participants/invitations; handle cleanup carefully.
- Overlapping events and user conflicts:
  - System can expose overlaps but not auto-resolve; optionally flag conflicts.
- Concurrency & race:
  - Two concurrent edits to the same occurrence or series: use DB transactions + optimistic locking (updated_at) and provide conflict responses (409).
- Timezone mismatches among organizer and participants:
  - Always store UTC; provide local rendering computed on client side or via server if requested.
- Deleted series with exceptions:
  - Keep audit/history for ability to restore; cascade or keep occurrences for history depending on retention policy.

Tradeoffs:
- Precompute vs on-the-fly:
  - Precompute improves read latency but increases storage and complexity; on-the-fly is simpler but CPU-heavy.
  - Hybrid (precompute near-term) balances both.
- Storing occurrences vs generating:
  - Storing simplifies queries and allows indexing: good for large calendars. But storing every occurrence for many long-lived series consumes space.
- Using RRULE strings vs normalized fields:
  - RRULE string is flexible and RFC-compliant; typed fields give easier querying but are limited. Store both (rrule text + parsed normalized fields) if you require queryable recurrence attributes.
- Performing splits for "future edits":
  - Splitting preserves historical data but increases number of events and complexity for invitations.

---

## 9) Notifications and invitations workflow

- Organizer creates event with participants -> system creates EventParticipant rows with status=invited.
- Notifications:
  - Optionally send invitations via email with action links. Accept/reject routed to API endpoints that update EventParticipant.status.
  - For recurring events, acceptances generally apply to series; accept/reject a single occurrence via EventException and participant exception mapping if needed.
- Participant-level single-occurrence responses:
  - Support per-occurrence responses by storing response records against occurrences (or create exception-level participant overrides).
- Audit trail:
  - Log all invites, responses, and edits for compliance.

---

## 10) Implementation checklist & recommendations

Libraries:
- python-dateutil (rrule), zoneinfo (stdlib) or pytz, Django, Django REST Framework, Celery, Redis

Configuration:
- DB timezone UTC
- Accept and parse ISO-8601 datetimes with tz
- Store tz as IANA strings

Security:
- Rate limit endpoints (especially expansions)
- Validate recurrence input server-side to avoid malicious/huge expansions (deny rules that generate >N occurrences quickly)
- Use RBAC for edit operations (organizer vs attendees)

Testing:
- Unit tests for recurrence expansion including DST cases, monthly edge cases, exceptions application
- Integration tests verifying split flow, invitations, and concurrency scenarios
- Load tests for calendar queries

---

## 11) Example flows (concise)

1) Create weekly event:
- POST /api/events with recurrence rrule -> store Event + RecurrenceRule -> enqueue background job to generate next 6-12 months occurrences.

2) Modify one occurrence:
- PATCH /api/events/{id}/?scope=single&occurrence_start=... -> create EventException for that original_start, enqueue update of EventOccurrence.

3) Change time for future occurrences:
- PUT /api/events/{id}/?scope=future&effective_from=2026-07-01 -> split series into old (until 2026-06-30) and new (from 2026-07-01) Event; migrate participants; recompute occurrences in both ranges.

---

## Files & code artifacts you might add to your repo (suggested)
- `events/models.py` (models shown above)
- `events/serializers.py` (DRF serializers for Event, RecurrenceRule, EventException)
- `events/views.py` (ViewSets with custom action handlers for scope param)
- `events/tasks.py` (Celery tasks to precompute occurrences)
- `requirements.txt` (Django, djangorestframework, python-dateutil, celery, redis)
- `README.md` (how to set up environment & run workers)

---

## Final notes and recommendations
- Start with a hybrid recurrence strategy (precompute sliding window) to balance read performance and storage.
- Encode RRULE in RFC5545 to maintain interoperability with calendar providers (Google/Outlook).
- Use exceptions table to implement single-occurrence edits; use series split approach for editing future occurrences.
- Invest in thorough unit tests around DST, last-day-of-month, and recurrence splitting.
- Consider adding a lightweight `recurrence_preview` API to let clients preview expansions before saving complex rules.

---

## Current todo status
- 1. Clarify requirements & plan — completed
- 2. Design high-level architecture — completed
- 3. Design database schema — completed
- 4. Recurring event handling strategy — completed
- 5. API design with endpoints — completed
- 6. Scalability & performance — completed
- 7. Edge cases & tradeoffs — completed
- 8. Provide example Django models/serializers — completed
- 9. Finalize document and display updated todo list — completed
- 10. Save design document to Markdown file — in-progress


---

Saved file path: `d:\event_management\docs\event_scheduling_design.md`
