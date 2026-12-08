# Technical decisions

Each decision lists the choice, the alternatives considered, and the trade-off accepted.
The final section answers the four engineering-reflection questions from the brief.

---

## 1. Multi-tenancy: shared schema with row-level isolation (+ optional federated cells)

**Decision.** One PostgreSQL database and schema, with `country_id` on every tenant-owned row and all
reads going through `core.tenancy.scope_to_user()`. A country that needs physical separation runs
the same image as its own *cell*, and HQ consumes only its aggregates over the API.

| Option | For | Against |
|---|---|---|
| **Shared schema, row-level** (chosen) | Simplest operations; cross-country aggregation is a `GROUP BY`; one migration path; adding a country is an `INSERT` | Isolation depends on application code, so a missing filter leaks data |
| Schema-per-tenant (`django-tenants`) | Stronger separation inside one DB | Migrations run N times; cross-country reporting needs `UNION`s across schemas; connection/search-path complexity; awkward for an HQ role that sees everything |
| Database-per-country | Strong isolation; satisfies residency | N databases to run, back up and migrate; central reporting needs federation anyway |

**Why.** With three countries and an HQ that must see across all of them, shared schema has the best
cost/benefit. Its main risk (a forgotten filter) is reduced by putting scoping in one function, using
it from a mixin, returning 404 for out-of-scope objects, and testing cross-country access on every
endpoint. Residency or sovereignty needs are met by the **federated cell**, which gives
database-per-country isolation *only where it is required* and reuses the same API contract.
**Next hardening step:** PostgreSQL Row-Level Security (`SET app.country_id` per request, a policy on
each tenant table) as a database-enforced backstop.

## 2. Customisation as data and strategies, not branches

**Decision.** Countries differ through reference data, `CountryConfiguration` fields, declarative
custom fields (`extra_data` validated against a per-country schema) and a **workflow registry**
(`records/workflows.py`), selected per country by key.

**Alternatives.** Per-country Django apps or subclasses everywhere (duplication, N code paths to
test); feature flags only (fine for toggles, poor for process differences); a general-purpose rules
engine or BPMN (powerful but heavy and hard to test for three countries).

**Trade-off.** Workflows are code, so a new process needs a release. That is deliberate: process
rules are business logic and should be reviewed and tested. Everything that is *configuration*
(formats, required fields, extra fields, which workflow) is editable without a deploy.

## 3. Roles: single role and country per user, enforced by a CHECK constraint

**Decision.** `User.role` ∈ {`lep_admin`, `country_admin`, `country_officer`, blank} and
`User.country`, with a DB constraint tying them together.

**Alternative.** A `Membership(user, country, role)` table, which supports regional managers
across several countries.

**Trade-off.** The brief's roles are one-country-or-global, and the simpler model makes the
invariant enforceable in the database and the scoping rule trivial. If multi-country staff appear,
migrating is mechanical: create `Membership` rows from the existing columns and change
`scope_to_user` to `country_id__in=user.memberships…`. That function is the only place that changes.

**Also:** LEP Administrators are **read-only** on records (least privilege, clear accountability);
a blank role means *no data access* (403), so a new or partially set-up account is safe by default.

## 4. Custom user model introduced up front

Swapping `AUTH_USER_MODEL` after data exists is notoriously painful in Django. The starter had no
migrations for user data, so the custom model was introduced in the first domain commit, before
any data. The local `db.sqlite3` from the starter must be deleted (see README).

## 5. API stack: Django REST Framework + SimpleJWT + django-filter + drf-spectacular

* **DRF**: the standard for Django APIs: permissions, throttling, pagination and serializers
  are mature and well understood by any reviewer or future maintainer.
* **JWT (SimpleJWT)** for API clients: stateless, so federated cells and mobile clients need no
  shared session store. Short access lifetime (15 min) with rotating, blacklisted refresh tokens
  limits the damage from a leaked token. **Session auth** is kept for the browser UI.
  *Alternative:* DRF's opaque `TokenAuthentication`. It is simpler, but tokens never expire unless
  you build expiry, and every request needs a DB lookup.
* **drf-spectacular**: an OpenAPI 3 schema generated from code, so docs cannot drift from behaviour.
* **No API PUT/PATCH/DELETE on records**: status changes go through a validated, audited action.
  Free-form edits would bypass the workflow. Corrections belong in an admin process with its own audit.

## 6. 404 for out-of-scope objects; 409 for duplicates

Returning 403 for "exists but not yours" confirms existence to an attacker; 404 does not.
Duplicate references are a *conflict with existing state* (409), distinct from malformed input
(400), which lets clients handle "already registered" specifically. The database unique constraint
backs this, and an `IntegrityError` from a race is also mapped to 409.

## 7. Rate limiting in the app, backed by Redis, evaluated early

DRF throttles with five scopes (see API.md). Two non-default choices:

* **Throttle before permission checks and count failed authentications.** DRF checks permissions
  first, so by default unauthenticated or forged-token requests are rejected *without being
  counted*. `ThrottleBeforePermissionsMixin` closes that gap.
* **Redis for counters** whenever more than one process runs. Per-process memory counters multiply
  the effective limit by the number of workers.

*Alternative:* gateway-only rate limiting (nginx, API gateway, WAF). In production that should be
the **first** line, but in-app limits are still needed because they know the *user* and the operation
(e.g. record writes), which the edge does not.

## 8. Central aggregation through a provider interface

`LocalStatsProvider` (SQL `GROUP BY`) and `FederatedStatsProvider` (HTTPS to a node's
`/api/v1/dashboard/`) return the same shape. A federated node is *the same application*; it simply
serves its own dashboard to a service account. This avoids writing a separate "agent" or sync
protocol, and means aggregates, not personal data, cross borders.

*Alternatives:* replicate all country data to HQ (simple queries, but violates the residency goal
and creates a second copy of PII); event streaming/CDC into a warehouse (the right long-term
answer for analytics at scale, but heavy for a prototype; noted under next steps).

Federation credentials: only the **name** of the secret is stored (`api_credential_ref`); the value
comes from the environment/secret manager. The prototype issues a bounded-lifetime JWT via
`issue_service_token`; production should use OAuth2 client-credentials or mTLS with automatic rotation.

## 9. Caching with version-stamped keys

Dashboard results are cached (default 60 s). Rather than tracking every key that mentions a
country, each country has a version counter bumped by record `post_save`/`post_delete` signals;
keys embed the versions. Local writes are reflected immediately and stale entries simply expire.
Caveat: `bulk_create`/`update()` bypass signals (used only by the seed command), so those
changes appear after at most one TTL.

## 10. Configuration and deployment

12-factor settings: every environment difference is an env var (README lists them). `DEBUG`
defaults to **False**, startup fails without a real secret key, and production security settings
switch on automatically. One container image serves every cell; migrations run as a separate
release job. PostgreSQL is the production DB (CI runs tests on it); SQLite remains for
one-command local setup.

## 11. Changes to the starter application

| Starter | Now | Why |
|---|---|---|
| Single `core` app, empty models | Apps `countries`, `accounts`, `records`, `analytics`; `core` keeps shared infrastructure + web UI | Separation by domain; each app is small and testable |
| Default `auth.User` | `accounts.User` (role + country) | Roles and tenant assignment need to live on the user, with DB constraints |
| `DEBUG` default `True`, hard-coded fallback secret | `DEBUG` default `False`; secret required outside debug; `.env` loader | Secure by default |
| SQLite only | `DATABASE_URL` (PostgreSQL preferred) | Production parity |
| Hard-coded dashboard numbers | Aggregated from the database (or federated nodes) | Requirement |
| "VE Operations" branding, `Africa/Kigali` TZ | "LEP Operations"; `TIME_ZONE=UTC` with per-country timezone on `Country` | Consistency; correct multi-country time handling |
| Plain `LoginView` | Login throttled per IP | Brute-force protection on the browser path too |

---

# Engineering reflection

## 1. How would you deploy and maintain this across Westeros, Essos and Ulthos?

* **Start centralised.** All three countries in the central cell: one PostgreSQL (managed, with
  PITR backups and a standby), Redis, and 2+ stateless app replicas behind a load balancer/WAF.
  This is the cheapest option to run and the fastest to patch.
* **Federate only for a concrete reason.** If, say, Essos law requires in-country storage, deploy the
  *same image* as an `essos` cell on in-country infrastructure. Then move Essos data (UUID keys make
  this collision-free), set Essos to `federated`, and HQ keeps working from aggregates.
* **One pipeline, many cells.** CI produces one tagged image. Releases go staging → central → country
  cells in a rolling wave, each in its own maintenance window. Migrations run as a release job using
  expand/contract so central and nodes can be one version apart. Infrastructure-as-code (e.g.
  Terraform module per cell) keeps cells identical apart from their variables.
* **Operate as one fleet.** Every log line carries `LEP_DEPLOYMENT_NAME`; ship logs and metrics to one
  place (respecting residency: ship metrics and security events, not payloads). Alert on `/health/`,
  error rates, 429 rates and federation failures (`partial: true`).
* **Secrets** in a secret manager per cell; federation credentials rotated automatically.
* **Ownership.** HQ engineering owns the platform and releases; each country owns its configuration,
  users and data, through admin roles that cannot affect other countries.

## 2. How would you accommodate a country introducing a substantially different workflow?

Climb the customisation ladder (ARCHITECTURE.md section 4) only as far as needed:

1. If the difference is **data** (extra fields, formats, different programs), it is configuration,
   so no code and no release.
2. If it is a **different process**, write a new `BaseWorkflow` subclass: its states, transitions,
   who may perform them, and validation hooks. Register it and point the country's `workflow_key`
   at it. It is unit-tested in isolation, and no other country's code path changes.
   `HouseholdVerificationWorkflow` and `DirectEnrolmentWorkflow` are worked examples.
3. If it needs **new states**, add them to the global `RecordStatus` superset (an additive migration);
   other workflows ignore states they do not use.
4. If it needs **new data structures** (e.g. household members as their own entity), add them as a new
   country-agnostic module behind a feature flag, so the capability exists for every country and is
   enabled for one, rather than forking the codebase.
5. Existing records are never silently reinterpreted. Switching a live country to a new workflow
   needs a data migration that maps old statuses to new ones, and the change is audited.

## 3. Biggest architectural or technical risks

| Risk | Why it matters | Mitigation in place / next |
|---|---|---|
| **Application-enforced isolation** | One new endpoint that skips `scope_to_user` could leak another country's data | Single scoping function + mixin; cross-country tests on every endpoint; 404 semantics. **Next:** PostgreSQL RLS as a backstop; a test that iterates all registered viewsets and asserts scoping |
| **Personal-data handling** | Beneficiary data is sensitive; rules differ per country | References instead of names; aggregates-only federation; audit trail. **Next:** field-level encryption for PII, retention jobs, a DPIA per country |
| **Federation trust and availability** | A compromised service token reads a node's aggregates; a slow node slows the dashboard | Read-only aggregates, bounded token lifetime, timeouts, graceful degradation. **Next:** mTLS/OAuth2 client credentials, circuit breaker, async refresh instead of request-time fetch |
| **JSON custom fields drift** | `extra_data` could become an untyped dumping ground | Strict declaration + validation; unknown keys rejected. **Next:** version the declarations; promote popular fields to columns |
| **Request-time aggregation** | `GROUP BY` over millions of rows on each cache miss | Country-leading indexes, cache. **Next:** materialised daily rollups / partitioning |
| **Audit gaps** | Only creations and status changes are audited; reads are not | Denied requests are logged. **Next:** read-access audit for sensitive endpoints, immutable log shipping |
| **Single-role users** | Real organisations get regional or multi-country staff | Documented migration path to a membership table (decision 3) |

## 4. With another week, what would I improve and why?

1. **PostgreSQL Row-Level Security** for all tenant tables, plus a meta-test that every API view is
   tenant-scoped. This turns the biggest risk, isolation in application code, into defence in depth.
2. **Proper service-to-service auth** for federation (OAuth2 client credentials or mTLS, automatic
   rotation, a dedicated `service` role limited to `/dashboard/`) and a **circuit breaker / background
   refresh** so the central dashboard never waits on a slow node.
3. **Record correction and data-quality flows**: an audited, reasoned `PATCH` for country admins,
   bulk CSV import with per-row validation reports, and duplicate detection across references.
4. **Observability**: request ids propagated across central → node calls, structured JSON logs,
   Prometheus metrics (latency, 4xx/5xx, throttles, federation health) and alerts.
5. **Analytics at scale**: nightly materialised rollups (per country/day/status/program), then a
   CDC or event stream into a warehouse for HQ reporting without load on operational databases.
6. **Self-service configuration UI** for country admins (custom fields, programs, districts) with
   validation and change history, instead of Django admin for platform superusers.
7. **Infrastructure as code** for a cell (Terraform module + Helm chart) and a load test to set the
   throttle rates from data rather than estimates.

These are ordered by risk reduction per day of work: security isolation first, resilience second,
then features and scale.
