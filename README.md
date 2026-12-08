# LEP Multi-Country Platform

A Django prototype that lets **Let's End Poverty** run operations in **Westeros, Essos and Ulthos**
from one platform. HQ gets a consolidated dashboard; each country works in isolation with its own
configuration, custom fields and workflow. Built on the provided starter (Django + Bootstrap),
extended with Django REST Framework, JWT auth, PostgreSQL and Redis.

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Architecture diagrams, multi-tenancy, customisation, central aggregation, deployment |
| [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md) | Decisions, alternatives and trade-offs, plus answers to the four reflection questions |
| [API.md](API.md) | Endpoints, authentication, authorization matrix, real request/response samples, errors, rate limits |
| [DATABASE.md](DATABASE.md) | ER diagram, constraints, indexes, migration strategy |

## Highlights

* **Country isolation in depth**: one scoping function for every query; out-of-scope objects return
  404; writes take the country from the user; DB CHECK/UNIQUE constraints; audit trail.
* **Country differences without code duplication**: per-country configuration, validated custom
  fields, and pluggable workflows (`standard`, `household_verification`, `direct_enrolment`).
* **Central dashboard from real data**, aggregated per country by a provider that is either local
  (SQL) or **federated** (a country node's API, aggregates only), with graceful degradation.
* **API security**: JWT with rotation and blacklist, role and country permissions, five-scope
  Redis-backed rate limiting (including failed-auth counting), and a non-leaky error envelope.
* **104 automated tests, 97% coverage**, run on SQLite and PostgreSQL; CI pipeline included.

## 1. Quick start (SQLite, about 2 minutes)

Requires Python 3.10+ (developed on 3.13).

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # sets DJANGO_DEBUG=True for local dev
rm -f db.sqlite3                     # remove any database from the original starter (custom user model)
python manage.py migrate
python manage.py seed_demo           # countries, users, 120/85/95 records
python manage.py runserver
```

Open http://127.0.0.1:8000/ and sign in. API docs (Swagger) are at http://127.0.0.1:8000/api/v1/docs/
once you are signed in.

**Demo users** (password `Demo-pass-2026!`, set with `seed_demo --password`):

| Username | Role | Sees |
|---|---|---|
| `lep_admin` | LEP Administrator (also Django superuser) | All countries, consolidated dashboard, read-only on records |
| `wes_admin`, `ess_admin`, `ult_admin` | Country Administrator | Own country; manages its users; admin-only workflow steps |
| `wes_officer`, `ess_officer`, `ult_officer` | Country Officer | Own country's records; create and progress records |

Try it from the command line:

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/token/ -H 'Content-Type: application/json' \
  -d '{"username":"wes_officer","password":"Demo-pass-2026!"}' | python -c 'import sys,json;print(json.load(sys.stdin)["access"])')
curl -s localhost:8000/api/v1/records/?status=registered -H "Authorization: Bearer $TOKEN"
curl -s localhost:8000/api/v1/countries/2/ -H "Authorization: Bearer $TOKEN"   # Essos -> 404 for a Westeros officer
```

## 2. Running with PostgreSQL and Redis

```bash
createdb lep
export DATABASE_URL=postgres://USER:PASSWORD@localhost:5432/lep
export REDIS_URL=redis://localhost:6379/0     # shared rate-limit counters + cache
python manage.py migrate && python manage.py seed_demo && python manage.py runserver
```

Or the full production-like stack (PostgreSQL 16, Redis, gunicorn, `DEBUG=False`):

```bash
docker compose up --build                     # runs migrations as a separate job first
docker compose exec web python manage.py seed_demo --force
# http://localhost:8000
```

## 3. Tests

```bash
python manage.py test                         # 104 tests
coverage run manage.py test && coverage report
DATABASE_URL=postgres://… python manage.py test   # same suite on PostgreSQL
```

The suite covers tenant isolation on every endpoint (cross-country reads/writes → 404/403),
role permissions, validation and country configuration, workflows, JWT flow (rotation replay,
inactive users), every throttle scope, error-envelope hygiene, DB constraints, federated
aggregation (mocked HTTP), cache invalidation and the management commands.

## 4. Environment variables

Settings are 12-factor. For local work put them in `.env` (loaded automatically; real environment
variables win). See `.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_DEBUG` | `False` | Debug mode. Production security settings switch on when false |
| `DJANGO_SECRET_KEY` | none (required unless debug) | Startup fails without it outside debug |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma separated |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | e.g. `https://lep.example.org` |
| `DJANGO_SECURE_SSL_REDIRECT` | `True` (when not debug) | Disable only if TLS terminates elsewhere and redirects are handled there |
| `DJANGO_HSTS_SECONDS` | `31536000` | HSTS max-age |
| `DATABASE_URL` | SQLite `db.sqlite3` | e.g. `postgres://lep:lep@db:5432/lep` |
| `DATABASE_CONN_MAX_AGE` | `60` | Persistent DB connections (seconds) |
| `REDIS_URL` | empty (in-process cache) | **Required with more than one worker** so throttle counters are shared |
| `LEP_DEPLOYMENT_NAME` | `central` | Which deployment cell this is; shown in logs and `/health/` |
| `NUM_PROXIES` | unset | Trusted reverse proxies, for the correct client IP in throttling |
| `THROTTLE_ANON` / `THROTTLE_AUTH` / `THROTTLE_USER_BURST` / `THROTTLE_USER_SUSTAINED` / `THROTTLE_RECORD_WRITE` | `30/min` / `5/min` / `60/min` / `2000/day` / `30/min` | Rate limits |
| `JWT_ACCESS_MINUTES` / `JWT_REFRESH_HOURS` | `15` / `24` | Token lifetimes |
| `FEDERATION_HTTP_TIMEOUT` | `5` | Seconds, central → country node |
| `DASHBOARD_CACHE_SECONDS` | `60` | Dashboard cache TTL (`0` disables) |
| `LOG_LEVEL` | `INFO` | Root log level |
| *name in `Country.api_credential_ref`* | none | Service token for a federated country node, e.g. `LEP_ESSOS_TOKEN` |

## 5. Project layout

```
accounts/     custom User (role + country), users API
analytics/    stats providers (local / federated), dashboard services + API, cache invalidation
core/         tenancy scoping, API infrastructure (permissions, throttling, errors, pagination),
              web UI, health check, management commands (seed_demo, issue_service_token)
countries/    Country tenant, CountryConfiguration, District, Program, custom-field engine, API
records/      OperationalRecord, AuditEvent, workflow registry, record services + API
ve_platform/  settings, URL routing, versioned API router (/api/v1/)
```

## 6. Federated country node (optional)

A country that must keep its data in-country runs the same image as its own cell:

```bash
# On the Essos node
LEP_DEPLOYMENT_NAME=essos DATABASE_URL=postgres://…/lep_essos python manage.py migrate
python manage.py createsuperuser --username svc_central   # superusers get the LEP admin role
python manage.py issue_service_token svc_central --hours 24   # -> token

# On the central platform
export LEP_ESSOS_TOKEN=<token>
# In Django admin set Essos: deployment_mode=federated, api_base_url=https://essos.example.org,
# api_credential_ref=LEP_ESSOS_TOKEN
```

The central dashboard then shows Essos with `"source": "federated"`. If the node is down, Essos
shows as unavailable and the response is marked `partial`. This was verified end-to-end with two
local instances during development.

## 7. Deployment considerations (summary)

* One image for every cell; configuration only through env vars and secrets.
* Run `python manage.py migrate` as a **release job**, not on container start. Use
  expand/contract migrations for zero-downtime rolling releases across cells.
* PostgreSQL with automated backups/PITR; Redis for throttling and cache; at least 2 app replicas
  behind a TLS-terminating load balancer/WAF; set `NUM_PROXIES` and `DJANGO_CSRF_TRUSTED_ORIGINS`.
* `python manage.py check --deploy` runs in CI and passes.
* Static files are collected at image build time and served by WhiteNoise (put a CDN in front at scale).

Full discussion: [ARCHITECTURE.md §6](ARCHITECTURE.md#6-deployment-and-maintenance-across-countries).

## 8. Development workflow

Work was done on short-lived feature branches merged into `develop` with `--no-ff`, so each
feature's commits stay grouped in history:

```
feature/foundation         settings, API infrastructure
feature/domain-models      tenancy models, records, constraints
feature/api-v1             scoping, auth, countries / records / users endpoints, tests
feature/dashboards         analytics providers, web dashboard, seed data
feature/deployment         Docker, compose, CI, federation tooling
docs/technical-documentation
```

`git log --graph --oneline develop` shows the structure. `main` still holds the untouched starter;
merge `develop` into `main` (or open a PR) for the final submission.

## 9. Assumptions and scope

* "Beneficiaries" in the brief are modelled as operational records (one registration per
  beneficiary per country). *Active* beneficiaries exclude `graduated` and `exited`.
* Beneficiary **references** are stored, not names, to minimise personal data in a prototype.
* Country Administrators manage users via the API; platform configuration (countries, custom
  fields, workflows) is managed by superusers in Django admin.
* UI is intentionally minimal, per the brief.
