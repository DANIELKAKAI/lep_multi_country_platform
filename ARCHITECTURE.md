# Architecture

This document explains how the LEP platform supports Westeros, Essos and Ulthos (and future
countries) from one codebase: how tenants are separated, how countries differ without code
duplication, how the central dashboard consolidates data, and how the system is deployed.
Decisions and their alternatives are argued in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md);
the schema is in [DATABASE.md](DATABASE.md); the API contract is in [API.md](API.md).

## 1. System overview

The platform is a **hub-and-spoke** system built from **one codebase and one container image**.
The same image runs as the central (HQ) platform and, where a country needs it, as an
independent country node. What differs between deployments is configuration, not code.

```mermaid
flowchart LR
    subgraph HQ["Central LEP platform (deployment cell: central)"]
        direction TB
        UI["Bootstrap web UI<br/>(session auth)"]
        API["REST API /api/v1<br/>(JWT auth)"]
        SVC["Domain services<br/>tenancy · workflows · analytics"]
        DB[("PostgreSQL<br/>shared-schema, row-level tenancy")]
        R[("Redis<br/>throttle counters · stats cache")]
        UI --> SVC
        API --> SVC
        SVC --> DB
        SVC --> R
    end

    WES["Westeros staff"] -->|HTTPS| API
    ULT["Ulthos staff"] -->|HTTPS| API
    HQS["LEP HQ staff"] -->|HTTPS| UI

    subgraph ESSN["Essos node (optional federated cell)"]
        EAPI["Same image<br/>/api/v1"] --> EDB[("Essos-resident<br/>PostgreSQL")]
    end

    ESS["Essos staff"] -->|HTTPS| EAPI
    SVC -->|"GET /api/v1/dashboard/?country_code=ESS<br/>service token · aggregates only"| EAPI
```

In the prototype all three countries run in **shared** mode on the central platform. A country is
switched to **federated** mode by setting `deployment_mode`, `api_base_url` and
`api_credential_ref` on its `Country` row; this path is implemented, tested with mocks, and was
verified end-to-end against a second running instance (see section 5).

## 2. Code structure

Django apps are split by domain responsibility, not by country. There is no `westeros` app and no
`if country == ...` anywhere in the code.

| App | Responsibility |
|---|---|
| `countries` | The tenant (`Country`), per-country `CountryConfiguration`, reference data (`District`, `Program`), custom-field engine |
| `accounts` | Custom `User` with `role` and `country`; users API |
| `records` | `OperationalRecord`, `AuditEvent`, workflow registry, record use-cases (`services.py`), records API |
| `analytics` | Stats providers (local / federated), aggregation services, dashboard API, cache invalidation |
| `core` | Cross-cutting: `tenancy.scope_to_user`, permissions, throttling, error envelope, pagination, web UI, management commands |
| `ve_platform` | Settings (12-factor, env-driven), URL routing, versioned API router |

Each layer has one job:

```mermaid
flowchart TB
    R["HTTP request"] --> A["Authentication<br/>JWT or session"]
    A --> T["Throttling<br/>(before permissions; failed auth counted)"]
    T --> P["Role permission<br/>HasPlatformRole · IsLEPAdmin · RecordAccess"]
    P --> S["Tenant scoping<br/>core.tenancy.scope_to_user()"]
    S --> V["Validation<br/>serializer + CountryConfiguration + workflow"]
    V --> D["Domain service<br/>records.services / analytics.services"]
    D --> DB[("Database constraints<br/>CHECK · UNIQUE · FK PROTECT")]
    D --> AU["AuditEvent + lep.audit log"]
```

## 3. Multi-tenancy and data isolation

**Model: shared database, shared schema, row-level tenancy**, with the country as the tenant key.
Every operational row carries a `country_id` (denormalised onto `OperationalRecord` even though it
is reachable through district/program, so the tenant filter is a single indexed column).

Isolation is enforced in **depth**, so a bug in one layer does not become a data leak:

1. **One scoping function.** `core/tenancy.py::scope_to_user()` is the only place that maps a user
   to the rows they may see: LEP Administrator → all; Country Admin/Officer → their country;
   anyone else → nothing. Every API viewset and the web dashboard build their querysets through it
   (`TenantScopedViewSetMixin`). Isolation can be reviewed in one 15-line function.
2. **Out-of-scope means 404, not 403.** Because scoping is applied to the queryset, a Westeros
   officer requesting an Essos record id gets *Not found*: callers cannot probe whether an id exists
   in another country. Record ids are UUIDs, so they are not enumerable either.
3. **Writes take the country from the caller, not the payload.** On `POST /records/` the country is
   the caller's assigned country. Supplying another country is a 403. District and program ids are
   resolved *only within the caller's country*, so a foreign id looks exactly like a non-existent one.
4. **Role permissions are orthogonal to scoping.** The consolidated dashboard is LEP-admin-only;
   LEP admins are read-only on records; officers cannot list users; country admins cannot create
   users outside their country or escalate anyone to LEP Administrator.
5. **The database refuses inconsistent states.** CHECK constraints make "country role without a
   country" and "LEP admin pinned to a country" impossible; `OperationalRecord.save()` rejects a
   district/program that belongs to a different country, regardless of which code path writes.
6. **Audit.** Record creations and status changes write an append-only `AuditEvent` (read-only even
   in Django admin); every 401/403 is logged to the `lep.audit` logger with user, path and IP.

**Hardening path (documented, not implemented):** PostgreSQL Row-Level Security policies keyed on a
per-connection `app.country_id` setting would add a database-enforced backstop for the shared
deployment. See TECHNICAL_DECISIONS.md, decision 1.

## 4. Country-specific customisation without code duplication

Variation is handled on a ladder, from cheapest to most powerful. Each country uses the lowest rung
that meets its needs:

| Rung | Mechanism | Example in the seed data |
|---|---|---|
| 1. Reference data | `District`, `Program` rows per country | Essos has *Food Security*, *Education Grants*, *Health Cover* |
| 2. Configuration | `CountryConfiguration` fields | Reference formats `^WES-\d{5}$` vs `^ESS-\d{5}$`; Ulthos does not require a district; backdating window |
| 3. Declarative custom fields | `CountryConfiguration.custom_fields` + `countries/customization.py` | Essos captures `household_size` (1–30) and `livelihood` (choice) in `extra_data`, strictly validated; unknown keys rejected |
| 4. Workflow strategy | `records/workflows.py` registry, selected by `workflow_key` | Westeros `standard`; Essos `household_verification` (adds *suspended*, needs household size before enrolment, suspension is admin-only); Ulthos `direct_enrolment` (records start *enrolled*) |
| 5. Separate deployment | `deployment_mode = federated` | A country with data-residency law runs its own node |

`GET /api/v1/countries/{id}/` returns the country's workflow (statuses, allowed transitions),
custom-field definitions, districts and programs, so a client can render the correct form for any
country without hard-coding it.

## 5. Central dashboard: consolidation across countries

The central dashboard never reads country tables directly. It asks a **stats provider** per country:

```mermaid
sequenceDiagram
    participant HQ as LEP admin
    participant C as Central /api/v1/dashboard/
    participant L as LocalStatsProvider
    participant F as FederatedStatsProvider
    participant N as Essos node /api/v1/dashboard/
    HQ->>C: GET (JWT, role = lep_admin)
    C->>C: cache hit? (version-stamped key)
    C->>L: shared countries (WES, ULT)
    L->>L: 4 grouped queries across all countries
    C->>F: federated countries (ESS)
    F->>N: GET ?country_code=ESS (service token, 5 s timeout)
    N-->>F: aggregates only
    F-->>C: CountryStats (or available=false)
    C-->>HQ: totals + per-country + partial flag
```

* Both providers return the same `CountryStats` shape, so consolidation logic is identical for
  shared and federated countries.
* **Only aggregates cross the boundary.** Beneficiary-level rows never leave a federated country.
* **Failure is contained.** An unreachable or misbehaving node yields `available: false` with a
  generic reason, and the response is marked `partial: true`; the rest of the dashboard still works.
  The detailed error is logged centrally, not returned to the client.
* **Caching:** results are cached (default 60 s) under keys that include a per-country version
  counter. Saving or deleting a record bumps its country's version, so the dashboard is never stale
  after a local write; federated data may be up to one TTL old.

Verified during development: a second instance (`LEP_DEPLOYMENT_NAME=essos`, its own database with
100 Essos records) served aggregates to the central instance, which reported Essos as
`source: federated, total_beneficiaries: 100`; with the node stopped, central returned
`partial: true` and continued to report Westeros and Ulthos.

## 6. Deployment and maintenance across countries

### Deployment cells

A **deployment cell** is one running copy of the image with its own database, Redis and secrets.
`LEP_DEPLOYMENT_NAME` identifies it in logs and on `/health/`.

```mermaid
flowchart LR
    CI["CI: tests on PostgreSQL,<br/>migration drift check,<br/>check --deploy, coverage gate"] --> IMG["Versioned image<br/>lep-platform:1.4.2"]
    IMG --> CEN["central cell<br/>WES + ULT (shared)"]
    IMG --> ESC["essos cell<br/>in-country / sovereign cloud"]
    IMG -.-> NEW["future country cell<br/>(only if regulation requires)"]
```

**Default:** a country lives in the central cell (cheapest to run, one place to patch).
**Exception:** a country moves to its own cell only for a concrete reason, such as data-residency law,
unreliable connectivity to HQ, or an in-country hosting mandate. Because it is the same image and
schema, this is an operational change (provision, migrate, move data, flip `deployment_mode`), not
a fork.

### How differences are absorbed

| Difference | Handled by |
|---|---|
| Infrastructure (cloud vs on-prem, region) | Same container; env-driven config (`DATABASE_URL`, `REDIS_URL`, `NUM_PROXIES`, hosts); no cloud-specific code |
| Regulation (residency, retention, consent) | Federated cell keeps rows in-country; only aggregates leave; `data_region` recorded per country; references instead of names to minimise PII |
| Operations (working hours, connectivity) | Per-country `timezone` used for date validation; cells can be patched in their own maintenance window; central tolerates a node being down |
| Process | Configuration / custom fields / workflow key (section 4) |

### Release process

1. Merge to `main` → CI builds and tests one image tag.
2. Deploy to **staging**, run `python manage.py migrate` as a one-off release job (never on
   container boot, so replicas cannot race).
3. Roll out **central first**, then federated cells in a rolling wave, each in its own maintenance
   window. Migrations follow **expand → migrate → contract** so old and new versions can run against
   the same schema during the wave.
4. API stays backward-compatible within `/api/v1`; the central provider only relies on fields
   present in v1, so central and nodes can be one release apart.

## 7. Security summary

* JWT access tokens (15 min) + rotating refresh tokens with blacklist (replay of a used refresh token fails).
* Layered throttling backed by Redis: per-IP anonymous and auth limits, per-user burst and daily
  limits, a tighter record-write limit; throttles run before permission checks and failed
  authentications are counted, so forged-token spraying is limited too.
* Consistent error envelope; unhandled errors return an opaque reference id, never a traceback.
* `DEBUG` defaults to off; startup fails without a real `DJANGO_SECRET_KEY`; HSTS, secure cookies,
  SSL redirect, `nosniff`, `X-Frame-Options: DENY` whenever `DEBUG` is off; `check --deploy` runs in CI.
* Request bodies capped at 1 MB; page size capped at 100.
* Federation secrets are never stored in the database, only the *name* of the secret.
