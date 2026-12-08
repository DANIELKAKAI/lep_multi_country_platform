# Database design

PostgreSQL 16 is the target database (CI runs the suite on it); SQLite is supported for
zero-setup local development. All tables are created by Django migrations in each app.

## ER diagram

```mermaid
erDiagram
    COUNTRY ||--|| COUNTRY_CONFIGURATION : "configured by"
    COUNTRY ||--o{ DISTRICT : has
    COUNTRY ||--o{ PROGRAM : runs
    COUNTRY |o--o{ USER : "employs (country roles)"
    COUNTRY ||--o{ OPERATIONAL_RECORD : owns
    DISTRICT |o--o{ OPERATIONAL_RECORD : "located in"
    PROGRAM ||--o{ OPERATIONAL_RECORD : "enrolled in"
    USER |o--o{ OPERATIONAL_RECORD : "created / updated by"
    USER |o--o{ AUDIT_EVENT : actor
    COUNTRY |o--o{ AUDIT_EVENT : "scoped to"

    COUNTRY {
        bigint id PK
        varchar code UK "WES, ESS, ULT"
        varchar name UK
        varchar timezone
        varchar currency
        bool is_active
        varchar deployment_mode "shared | federated"
        varchar data_region
        varchar api_base_url "federated only"
        varchar api_credential_ref "NAME of secret, never the secret"
    }
    COUNTRY_CONFIGURATION {
        bigint id PK
        bigint country_id FK,UK
        varchar workflow_key "registry key"
        varchar beneficiary_reference_pattern "regex"
        bool require_district
        int max_backdate_days
        jsonb custom_fields "validated field definitions"
        jsonb feature_flags
    }
    DISTRICT {
        bigint id PK
        bigint country_id FK
        varchar code "unique per country"
        varchar name "unique per country"
        bool is_active
    }
    PROGRAM {
        bigint id PK
        bigint country_id FK
        varchar code "unique per country"
        varchar name
        bool is_active
    }
    USER {
        bigint id PK
        varchar username UK
        varchar role "lep_admin | country_admin | country_officer | blank"
        bigint country_id FK "NULL for lep_admin / unassigned"
        bool is_active
    }
    OPERATIONAL_RECORD {
        uuid id PK
        bigint country_id FK "tenant key"
        varchar beneficiary_reference "unique per country"
        bigint district_id FK "nullable (config)"
        bigint program_id FK
        varchar status
        date registration_date
        jsonb extra_data "country custom fields"
        bigint created_by_id FK
        bigint updated_by_id FK
        timestamptz created_at
        timestamptz updated_at
    }
    AUDIT_EVENT {
        bigint id PK
        timestamptz occurred_at
        bigint actor_id FK
        bigint country_id FK
        varchar action
        varchar target_type
        varchar target_id
        jsonb metadata
        inet ip_address
    }
```

Every domain table also has `created_at` / `updated_at` (from `core.models.TimeStampedModel`).
`USER` additionally carries Django's standard auth columns.

## Integrity rules and where they are enforced

| Rule | Enforcement |
|---|---|
| A country role has exactly one country; LEP admins and unassigned users have none | `CHECK user_role_country_consistent` (DB) + `User.clean()` + API serializer |
| A federated country must declare its node URL and credential reference | `CHECK country_federated_requires_api` (DB) |
| Beneficiary reference unique **within** a country (the same reference may exist in two countries) | `UNIQUE (country_id, beneficiary_reference)` (DB); API pre-check returns 409; an `IntegrityError` race is also mapped to 409 |
| District / program codes unique within a country | `UNIQUE (country_id, code)` on each (DB) |
| A record's district and program belong to the record's country | `OperationalRecord.save()` → `clean()` on **every** save path; API resolves ids only within the caller's country |
| Countries, districts, programs and users that have records cannot be deleted | `ON DELETE PROTECT` FKs, so history is never silently cascaded away |
| `extra_data` only contains declared, correctly typed fields | `countries.customization.clean_extra_data` on create and on transition |
| Custom field declarations are well-formed | `validate_field_definitions` validator on `custom_fields` |
| Status changes follow the country's workflow | `records.workflows` + `transition_record` under `SELECT … FOR UPDATE` |
| Audit trail is append-only | No update/delete paths in code; Django admin denies add/change/delete |

## Indexes

Every tenant query filters on `country_id` first, so composite indexes lead with it.

| Index | Serves |
|---|---|
| `record_unique_reference_per_country (country_id, beneficiary_reference)` | Duplicate checks and exact reference lookups. Prefix search (`?search=WES-001`) is case-insensitive `LIKE 'x%'`; at scale add a `(country_id, upper(beneficiary_reference) varchar_pattern_ops)` index so it is index-served under non-C collations |
| `record_country_status_idx (country_id, status)` | Dashboard status breakdown, `?status=` filter |
| `record_country_regdate_idx (country_id, registration_date DESC)` | Default list ordering, date-range filters, "last 30 days" |
| `record_country_program_idx (country_id, program_id)` | Program breakdown and filter |
| `record_country_district_idx (country_id, district_id)` | District breakdown and filter |
| `user_country_role_idx (country_id, role)` | Country admins listing their staff |
| `audit_country_time_idx (country_id, occurred_at DESC)` | Per-country audit review |
| `audit_target_idx (target_type, target_id)` | History of one record |

Dashboard statistics are computed with a handful of `GROUP BY` queries across all requested
countries at once (not one query per country), then cached under version-stamped keys.

**At scale** (millions of records): add a materialised daily `country_stats` rollup refreshed by
a job, and consider declarative partitioning of `operational_record` by `country_id` (list
partitioning), which also eases per-country archiving and moving a country to its own cell.

## Why these shapes

* **UUID primary key on records**: not enumerable across tenants, safe to generate on
  offline devices and in separate country cells without collisions, which matters for federation
  and future data moves. Reference data keeps compact integer keys.
* **`country_id` denormalised on records**: one indexed predicate for isolation, instead of joins
  through district/program; the cost (keeping it consistent) is covered by the save-time check.
* **JSON for `extra_data`, not EAV or per-country columns**: no schema migration per country
  form change; validated against a declaration so it never becomes a dumping ground; queryable with
  PostgreSQL JSONB operators and indexable with GIN if a field becomes a common filter. If a custom
  field becomes universal, it is promoted to a real column through a normal migration.
* **Beneficiary *reference*, not name**: data minimisation. Personal data should be added only
  once each country's lawful basis and retention rules are defined, ideally in a separate,
  access-controlled table.
* **No hard deletes of records**: exits are a workflow status, keeping history and aggregates honest.

## Migrations and schema change across environments

* Migrations are code: generated by `makemigrations`, reviewed in pull requests, and CI fails if
  models and migrations drift (`makemigrations --check --dry-run`).
* They run as a **separate release step** (`python manage.py migrate` as a one-off job / the
  `migrate` service in docker-compose), never on container start.
* Because every cell runs the same image and schema, the same migration files run in **central and
  every country cell**. The rollout order is staging → central → country cells.
* Breaking changes use **expand → migrate → contract** across releases (add nullable column →
  backfill with a data migration / batched job → switch code → drop old column later), so mixed
  versions can coexist during a rolling, multi-country rollout.
* Large tables: create indexes with `AddIndexConcurrently` (PostgreSQL) in non-atomic migrations;
  run backfills in batches outside the migration transaction.
* Back up before each production migration; for anything non-reversible, the rollback plan is
  restore-from-backup, written down in the release notes.
* The custom user model was introduced **before any data existed**, which is the only safe moment
  in Django; this is noted in TECHNICAL_DECISIONS.md.
