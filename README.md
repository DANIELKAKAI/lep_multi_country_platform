# LEP Multi-Country Platform - Starter Project

This is a small Django + Bootstrap starter application for the Full-Stack Engineer assessment.

The UI is intentionally minimal. **Visual design is not a major assessment criterion.** Spend your time on architecture, multi-tenancy, database design, API design, security, tests, Git workflow, and technical documentation.

## 1. Requirements

- Python 3.10+
- pip
- SQLite is configured for local development. You may change to PostgreSQL and document the setup.

## 2. Run locally

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/

The starter includes a basic login page and a placeholder dashboard. Sign in using the superuser account you create.

## 3. What is already provided

- Django project and app structure.
- Basic Bootstrap layout and navigation.
- Django authentication login/logout.
- Placeholder dashboard with illustrative country cards.
- A basic health-check page.
- A small starter test.
- SQLite configuration for quick local setup.

## 4. What you are expected to design and implement

The following are intentionally **not implemented**:

- Country / tenant data model and tenant isolation.
- User-to-country assignments and role/permission model.
- Operational records and country-specific configurations.
- VE central dashboard data aggregation.
- REST API endpoints and API documentation.
- API authentication strategy beyond the starter's browser login.
- Rate limiting, throttling, abuse prevention, and security hardening.
- Production deployment architecture.

You may restructure or replace parts of the starter if you can explain why. Do not treat the existing project structure as a required architecture.

## 5. Business context

Let's End Poverty (LEP) operates in Westeros, Essos, and Ulthos. The platform should support country-level operations while allowing a central LEP team to view consolidated information.

For the assessment, use these illustrative figures only:

| Country | Illustrative beneficiary count |
|---|---:|
| Westeros  | 120 |
| Essos | 85 |
| Ulthos | 95 |

These figures are placeholders for the UI, not persisted business data. Your implementation should decide how operational data is represented and retrieved.

Suggested initial operational record fields (you may justify changes):

- Beneficiary name or reference
- Country
- District
- Program
- Status
- Registration date

Suggested user roles to consider:

- LEP Administrator: authorized to view information across all countries.
- Country Administrator: manages users and records for an assigned country.
- Country Officer: accesses permitted records for their assigned country.

You may propose a different role model if you document the reasoning.

## 6. API expectations

Implement and document APIs that provide at least the following capabilities. You may adjust URL patterns and response formats, but explain your choices.

| Capability | Expected behaviour |
|---|---|
| List countries | Return only countries the authenticated user is allowed to see. |
| Country details | Return details for a country, subject to authorization. |
| Central dashboard | Return consolidated operational statistics for authorized LEP users. |
| Country dashboard | Return statistics for one country, subject to authorization. |
| List operational records | Support appropriate filtering and pagination. |
| Create operational record | Validate input and enforce country-level permissions. |

At least two endpoints must be functional. A stronger submission will implement the core capabilities above and include at least 30% cooverage tests.

## 7. Required documentation

Add these files (or equivalent documentation):

- `ARCHITECTURE.md`: architecture diagram and explanation of multi-tenancy, country customization, and central aggregation.
- `TECHNICAL_DECISIONS.md`: important choices, alternatives considered, and trade-offs.
- `API.md`: endpoints, authentication, permissions, example requests/responses, errors, and rate limits.
- Database ER diagram or schema documentation.
- Update this README with any additional setup, environment variables, and deployment instructions.

## 8. Git expectations

Clone the starter app and work using your personal git repo. Commit changes incrementally using clear messages that describe the change. Do not squash your work into one final commit.

Note: Your commit history is part of the assessment. It should reflect your actual development process.

## 9. Scope and time

- Complete the assessment within 2 days of receiving it.
- The application is not expected to be production-ready.
- The Bootstrap UI is provided as a convenience. **UI polish and visual design carry little weight in the evaluation.**
- Prioritize a sound, secure, maintainable implementation and explain anything you could not complete.

## 10. Submission

Please submit your assessment by sharing a link to your personal Git repository. The repository must be set to public to allow our team to access and review your code and commit history.

Once completed, send the repository link to the email that will be communicated to you, within the two-day assessment period.

Please ensure that your repository contains all required source code, documentation, and the complete Git commit history.

Thank you for your time and interest. We wish you all the best with the assessment.git sta