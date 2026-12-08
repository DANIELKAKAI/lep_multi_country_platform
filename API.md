# API reference (v1)

Base URL: `/api/v1/`. JSON in and out. Interactive OpenAPI docs: `/api/v1/docs/` (Swagger UI) and
the raw schema at `/api/v1/schema/`, both behind authentication so the attack surface is not published.

All examples below are real responses captured from the seeded demo (`python manage.py seed_demo`);
long lists are trimmed with `…`.

## 1. Authentication

| Client | Mechanism |
|---|---|
| API clients, mobile apps, integrations | **JWT bearer**: `Authorization: Bearer <access>` |
| Browser UI and browsable API | Django session (+ CSRF) |
| Central platform → federated country node | Bearer token for a node-local service account (`manage.py issue_service_token`) |

```http
POST /api/v1/auth/token/
Content-Type: application/json

{"username": "wes_officer", "password": "Demo-pass-2026!"}
```
```json
200 OK
{"refresh": "eyJhbGciOiJIUzI1NiIs…", "access": "eyJhbGciOiJIUzI1NiIs…"}
```

| Endpoint | Purpose |
|---|---|
| `POST /auth/token/` | Username + password → access (15 min) + refresh (24 h) |
| `POST /auth/token/refresh/` | `{"refresh": …}` → new access **and** new refresh. The old refresh token is blacklisted; replaying it returns 401 |
| `POST /auth/token/revoke/` | `{"refresh": …}` → blacklists it (logout) |
| `GET /me/` | The caller's profile, role and country |

Wrong username and wrong password produce the *same* 401 body, so the endpoint does not reveal
which accounts exist. Inactive users cannot obtain tokens. Lifetimes are configurable
(`JWT_ACCESS_MINUTES`, `JWT_REFRESH_HOURS`).

## 2. Authorization model

Two independent checks run on every request:

1. **Role permission**: may this role do this kind of thing at all? (403 if not)
2. **Country scope**: which rows exist for this user? Everything outside the user's scope is
   invisible, so a request for it returns **404**, not 403, to avoid confirming that it exists.

| Capability | LEP Administrator | Country Administrator | Country Officer | Authenticated, no role |
|---|---|---|---|---|
| List / view countries | all | own country | own country | 403 |
| Consolidated dashboard `/dashboard/` | ✅ | 403 | 403 | 403 |
| Country dashboard | any country | own country | own country | 403 |
| List / view records | all countries | own country | own country | 403 |
| Create records | 403 (read-only by design) | own country | own country | 403 |
| Transition record status | 403 | own country, incl. admin-only targets (`exited`, `suspended`) | own country, non-admin targets | 403 |
| List / view users | all | own country's staff | 403 | 403 |
| Create users | any role / country | country staff in own country only | 403 | 403 |

Why LEP Administrators are read-only on records: HQ monitors and countries own their data. That
keeps least privilege and leaves one accountable country actor on every record change. Platform
superusers can still correct data through Django admin, which is outside the API.

## 3. Conventions

### Errors
Every error uses one envelope:

```json
{"error": {"status": 404, "code": "not_found", "message": "Not found."}}
```

| Status | `code` | When |
|---|---|---|
| 400 | `validation_error` | Invalid input; `details` maps field → messages |
| 401 | `not_authenticated` / `authentication_failed` / `token_not_valid` | Missing, invalid or expired credentials (`WWW-Authenticate: Bearer realm="api"`) |
| 403 | `permission_denied` | Role not allowed, or writing to another country |
| 404 | `not_found` | Does not exist **or** is outside your country scope |
| 405 | `method_not_allowed` | e.g. `PATCH`/`DELETE` on records |
| 409 | `conflict` | Duplicate beneficiary reference within the country |
| 429 | `throttled` | Rate limit hit; includes `retry_after_seconds` and a `Retry-After` header |
| 500 | `server_error` | Unexpected error. The body has only an opaque `reference` that matches the server log line; no stack traces or internals |

Every 401 and 403 is also logged to the `lep.audit` logger with user id, path and client IP.

### Pagination
Page-number pagination: `?page=2&page_size=50`. Default 25, **maximum 100** (larger values are
clamped) to prevent bulk extraction and very expensive requests.

```json
{"count": 8, "page": 1, "page_size": 2, "total_pages": 4,
 "next": "http://127.0.0.1:8000/api/v1/records/?page=2&page_size=2&program=1&status=verified",
 "previous": null, "results": […]}
```

### Filtering, search and ordering
`?ordering=field` / `?ordering=-field`; `?search=` where noted. Filters never widen scope: a
Westeros officer asking for `?country=2` simply gets zero results.

## 4. Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/countries/` | Countries visible to the caller. Filters: `is_active`, `deployment_mode`; `search` (name, code); ordering `name`, `code` |
| GET | `/countries/{id}/` | Country detail plus configuration: workflow, statuses, transitions, custom fields, districts, programs |
| GET | `/countries/{id}/dashboard/` | Statistics for one country |
| GET | `/dashboard/` | Consolidated statistics across all active countries (LEP admins). `?country_code=ESS` restricts to one country; federated nodes expose this to the central platform |
| GET | `/records/` | Records in scope. Filters below |
| POST | `/records/` | Create a record in your country |
| GET | `/records/{id}/` | One record (UUID) |
| POST | `/records/{id}/transition/` | Change status according to the country workflow |
| GET | `/users/` | Users in scope. Filters: `role`, `country`, `is_active`; `search` (username, email, names) |
| GET | `/users/{id}/` | One user |
| POST | `/users/` | Create a user (admins only, see matrix) |
| GET | `/me/` | Current user |

Records are deliberately not editable (`PUT`/`PATCH`) or deletable over the API. Status changes go
through the validated, audited `transition` action; exits are a status, not a delete.

### GET /countries/
```http
GET /api/v1/countries/
Authorization: Bearer <wes_officer token>
```
```json
200 OK
{"count": 1, "page": 1, "page_size": 25, "total_pages": 1, "next": null, "previous": null,
 "results": [{"id": 1, "code": "WES", "name": "Westeros", "timezone": "Europe/London",
              "currency": "GBP", "is_active": true, "deployment_mode": "shared", "data_region": "eu-west"}]}
```
Same officer, another country: `GET /api/v1/countries/2/` gives
`404 {"error": {"status": 404, "code": "not_found", "message": "Not found."}}`.

### GET /countries/{id}/
```json
200 OK
{
  "id": 2, "code": "ESS", "name": "Essos", "timezone": "Asia/Dubai", "currency": "AED",
  "is_active": true, "deployment_mode": "shared", "data_region": "me-central",
  "configuration": {
    "workflow": {
      "key": "household_verification",
      "label": "Household verification (adds suspension, household checks)",
      "initial_status": "registered",
      "statuses": ["registered", "verified", "enrolled", "suspended", "graduated", "exited"],
      "transitions": {"registered": ["exited", "verified"], "verified": ["enrolled", "exited"],
                      "enrolled": ["exited", "graduated", "suspended"], "suspended": ["enrolled", "exited"],
                      "graduated": [], "exited": []}
    },
    "beneficiary_reference_pattern": "^ESS-\\d{5}$",
    "require_district": true,
    "max_backdate_days": 365,
    "custom_fields": [
      {"key": "household_size", "type": "integer", "min": 1, "max": 30, "label": "Household size"},
      {"key": "livelihood", "type": "choice", "options": ["farming", "fishing", "trading", "other"]}
    ],
    "feature_flags": {}
  },
  "districts": [{"id": 6, "code": "BR", "name": "Braavos"}, …],
  "programs": [{"id": 4, "code": "ED", "name": "Education Grants"}, …]
}
```

### GET /dashboard/ (LEP Administrator)
```json
200 OK
{
  "generated_at": "2026-12-07T13:00:20.617843+00:00",
  "partial": false,
  "totals": {
    "countries": 3, "countries_available": 3,
    "total_beneficiaries": 300, "active_beneficiaries": 208, "registrations_last_30_days": 35,
    "by_status": {"enrolled": 89, "exited": 51, "graduated": 41, "registered": 83, "suspended": 12, "verified": 24}
  },
  "countries": [
    {"country_id": 2, "code": "ESS", "name": "Essos", "deployment_mode": "shared", "source": "local",
     "available": true, "error": null, "total_beneficiaries": 85, "active_beneficiaries": 63,
     "registrations_last_30_days": 9, "last_registration_date": "2026-12-06",
     "by_status": {"enrolled": 13, "exited": 13, "graduated": 9, "registered": 30, "suspended": 12, "verified": 8},
     "by_program": [{"code": "ED", "name": "Education Grants", "count": 19}, …],
     "by_district": [{"code": "BR", "name": "Braavos", "count": …}, …]},
    …
  ]
}
```
"Active" excludes `graduated` and `exited`. When a federated node is unreachable, its entry has
`"available": false, "error": "Country node unreachable or returned an invalid response."`, it is
left out of the totals, and `"partial": true`. A country officer calling this endpoint gets:
`403 {"error": {"status": 403, "code": "permission_denied", "message": "Only LEP Administrators can access consolidated cross-country data."}}`

### GET /countries/{id}/dashboard/
Same per-country object as above, plus `generated_at`. Scoped like country detail (404 outside scope).

### GET /records/
| Filter | Example |
|---|---|
| `country` (id), `country_code` | `?country_code=ess` (useful for LEP admins) |
| `district`, `program` (ids) | `?program=1` |
| `status` (repeatable) | `?status=registered&status=verified` |
| `registered_from`, `registered_to` | `?registered_from=2026-01-01&registered_to=2026-06-30` |
| `search` | Case-insensitive prefix of `beneficiary_reference`: `?search=WES-001` |
| `ordering` | `registration_date`, `created_at`, `beneficiary_reference`, `status` (default `-registration_date,-created_at`) |

```json
200 OK  GET /api/v1/records/?status=verified&program=1&page_size=2
{"count": 8, "page": 1, "page_size": 2, "total_pages": 4, "next": "…?page=2…", "previous": null,
 "results": [{
   "id": "2ecbba8c-3887-4418-9c69-63b3d23608da",
   "beneficiary_reference": "WES-00089",
   "country": {"id": 1, "code": "WES", "name": "Westeros"},
   "district": {"id": 2, "code": "WF", "name": "Winterfell"},
   "program": {"id": 1, "code": "CT", "name": "Cash Transfers"},
   "status": "verified", "registration_date": "2026-11-16", "extra_data": {},
   "created_by": "wes_officer",
   "created_at": "2026-12-07T12:59:26.336546Z", "updated_at": "2026-12-07T12:59:26.336547Z"}, …]}
```

### POST /records/
| Field | Rules |
|---|---|
| `beneficiary_reference` | Required; trimmed, upper-cased; must match the country's `beneficiary_reference_pattern`; unique in the country (409) |
| `program` | Required; id of an active program **in your country** |
| `district` | Id of an active district in your country; required unless the country sets `require_district = false` |
| `registration_date` | Required; not in the future (judged in the **country's** timezone); not older than `max_backdate_days` |
| `extra_data` | Object validated against the country's `custom_fields`; unknown keys rejected |
| `country` | Optional; if present it must equal your country (otherwise 403) |
| `status` | Ignored; the initial status comes from the country's workflow (`registered`, or `enrolled` in Ulthos) |

```http
POST /api/v1/records/
Authorization: Bearer <wes_officer token>
Content-Type: application/json

{"beneficiary_reference": "wes-00500", "district": 1, "program": 1, "registration_date": "2026-12-01"}
```
```json
201 Created
Location: http://127.0.0.1:8000/api/v1/records/28562f89-32a5-4ca4-9081-adf8fe02bfdc/

{"id": "28562f89-32a5-4ca4-9081-adf8fe02bfdc", "beneficiary_reference": "WES-00500",
 "country": {"id": 1, "code": "WES", "name": "Westeros"},
 "district": {"id": 1, "code": "KL", "name": "King's Landing"},
 "program": {"id": 1, "code": "CT", "name": "Cash Transfers"},
 "status": "registered", "registration_date": "2026-12-01", "extra_data": {},
 "created_by": "wes_officer", "created_at": "2026-12-07T13:01:22.286632Z", "updated_at": "2026-12-07T13:01:22.286644Z"}
```

Error examples (all captured):
```json
409  {"error": {"status": 409, "code": "conflict", "message": "A record with this beneficiary reference already exists in this country."}}

400  {"error": {"status": 400, "code": "validation_error", "message": "The request contained invalid data.",
      "details": {"beneficiary_reference": ["Does not match this country's reference format (^WES-\\d{5}$)."],
                  "district": ["Invalid pk \"4\" - object does not exist."],
                  "registration_date": ["Registration date cannot be in the future."]}}}
```
(District 4 exists, but in Essos, so a Westeros officer sees it as non-existent.)
```json
403  {"error": {"status": 403, "code": "permission_denied", "message": "You can only create records in your assigned country."}}
```

### POST /records/{id}/transition/
```http
POST /api/v1/records/{id}/transition/
{"status": "enrolled", "note": "Household visit done", "extra_data": {"household_size": 4}}
```
* `status` must be an allowed next status in the country's workflow; otherwise 400 with the allowed list.
* Admin-only targets (`exited`; in Essos also `suspended`) return 400 for officers.
* `extra_data` (optional) is merged into the record and re-validated. Essos uses this to capture
  `household_size` at verification, which its workflow requires before `enrolled`.
* Runs under a row lock (`SELECT … FOR UPDATE`) and writes an `AuditEvent` with from/to/note.

### GET /users/, POST /users/
```http
POST /api/v1/users/
Authorization: Bearer <wes_admin token>
{"username": "new_officer", "password": "c0rrect-Horse-battery", "role": "country_officer"}
```
The country defaults to the admin's own. A country admin trying `"role": "lep_admin"` or another
country's id gets 403. Passwords go through Django's validators (min 10 chars, not common, not
numeric-only, not similar to the username) and are write-only.

## 5. Rate limiting and abuse prevention

| Scope | Applies to | Keyed by | Default |
|---|---|---|---|
| `auth` | token obtain / refresh / revoke, browser login | client IP | 5/min |
| `anon` | unauthenticated requests **and failed authentications** | client IP | 30/min |
| `user_burst` | every authenticated request | user | 60/min |
| `user_sustained` | every authenticated request | user | 2000/day |
| `record_write` | `POST` on records (create, transition) | user | 30/min |

* All rates can be overridden with env vars (`THROTTLE_AUTH=10/min`, …).
* Counters live in **Redis** (`REDIS_URL`) so every worker and replica shares them; without Redis a
  per-process memory cache is used (fine for development only).
* Throttles are evaluated **before** permission checks, and failed authentications are counted, so
  spraying forged or stolen tokens is limited and not just rejected for free.
* Behind a load balancer, set `NUM_PROXIES` so the client IP is taken from the right
  `X-Forwarded-For` hop and cannot be spoofed by the client.
* Other protections: 1 MB request body cap, max 200 form fields, page size ≤ 100, JSON-only
  renderer in production, strict validation of custom-field JSON, and federation calls with timeouts.
* Production should add edge protection in front of the app (WAF / CDN rate rules, bot protection);
  in-app limits are the second line.

## 6. Versioning

The API is mounted at `/api/v1/`. Additive changes (new fields, endpoints, filters) stay in v1.
A breaking change ships as `/api/v2/` alongside v1 until clients, including federated country
nodes running an older release, have migrated.
