# InvoiceFlow

Invoice, document and payment management for small businesses: upload invoice PDFs or
photos, let AI extract the details, review and confirm them, record full or partial
payments, and see what's overdue, due soon and outstanding at a glance.

**Stack:** Django 5 + Django REST Framework + PostgreSQL (backend) · React 18 + TypeScript +
Vite + React Query (frontend) · Google Gemini for extraction.

## Features

- **Auth & workspaces:** email/password accounts, session cookies with CSRF protection, every
  query scoped to the user's workspace.
- **Customers & suppliers:** CRUD with validation (GSTIN check digit, PAN, phone, email, bank
  account), custom fields (text / number / date / dropdown with optional formats), an "Other"
  party type with a custom label, archive/restore.
- **Invoices from documents:** upload PDF/JPG/PNG (type sniffed server-side, 10 MB limit),
  AI extraction with confidence highlighting, review and confirm, duplicate warnings,
  archive/unarchive, authenticated document viewing.
- **Payments:** full, partial and confirmed overpayments; idempotent submissions; receipts;
  balances and statuses always derived from payments (never stored).
- **Dashboard:** receivables/payables, overdue and due-soon alerts, weekly/monthly/yearly
  payment activity chart, recent payments.
- **Search, filters & export:** status chips, direction, party, date range, sorting; CSV export
  of invoices and payments with the same filters.
- **Audit log:** confirmations, archives, deletions, payment and party changes are recorded
  (`GET /api/audit-log/`).

## Prerequisites

- Python 3.12
- Node.js 20 LTS
- PostgreSQL 15
- Google Gemini API key (free tier at [aistudio.google.com](https://aistudio.google.com/apikey))

## Setup

### 1. Clone and create a virtual environment

```bash
git clone <repository-url>
cd invoiceflow
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate
```

### 2. Backend setup

Create an empty PostgreSQL database and a user for it first (e.g. `invoiceflow` /
`invoiceflow_user`).

```bash
cd backend
pip install -r requirements/dev.txt
cp .env.example .env          # Windows: copy .env.example .env
# Edit .env: set DATABASE_URL, SECRET_KEY and GEMINI_API_KEY (see the table below)
python manage.py migrate
python manage.py seed         # optional: load demo data
python manage.py runserver    # http://localhost:8000
```

`python manage.py check` warns if the Gemini key is missing or `GEMINI_MODEL` looks wrong.
Without a key the app still works; extraction just falls back to manual entry.

### 3. Frontend setup (new terminal)

```bash
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

The Vite dev server proxies `/api` to `http://localhost:8000`, so the browser talks to one
origin and session/CSRF cookies just work.

### 4. Log in

Open <http://localhost:5173> and register, or, after `python manage.py seed`, use the demo
account: **demo@invoiceflow.app / Demo@1234**.

The seed command is idempotent (it skips if the demo user already exists). It creates a
"Demo Company" workspace with 5 parties, 20 confirmed invoices over the last 90 days
(12 incoming, 8 outgoing; 6 paid incl. 1 overpaid, 5 partially paid, 9 unpaid; overdue,
due-soon, not-due and no-due-date examples), 1 archived invoice, payments, a generated PDF for
every invoice, and audit-log entries.

## Running tests

```bash
cd backend
pytest
```

Tests never call the real Gemini API (the SDK is mocked) and store uploads in a temporary
directory.

## Linting

```bash
# backend
cd backend
ruff check .
ruff format .

# frontend
cd frontend
npm run lint
npm run build                 # type-checks with tsc, then builds
```

## Environment variables

All configuration comes from `backend/.env` (template: `backend/.env.example`). Never commit
`.env`.

| Variable | Example | Description |
|---|---|---|
| `SECRET_KEY` | `change-me-to-a-long-random-string` | Django secret key. Use a long random value; keep it secret. |
| `DEBUG` | `True` | Debug mode. Must be `False` in production. |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names the server answers to. |
| `DATABASE_URL` | `postgres://invoiceflow_user:password@localhost:5432/invoiceflow` | PostgreSQL connection URL. URL-encode special characters in the password (`@` → `%40`). |
| `ALLOWED_ORIGIN` | `http://localhost:5173` | Frontend origin: trusted for CSRF and used in links (e.g. password reset). |
| `PASSWORD_RESET_TIMEOUT` | `3600` | Password-reset link lifetime, in seconds. |
| `SESSION_COOKIE_SECURE` | `False` | Send session/CSRF cookies over HTTPS only. Set `True` in production. |
| `UPLOAD_DIR` | `uploads/` | Where uploaded documents are stored (relative paths resolve from `backend/`). Never served publicly. |
| `MAX_UPLOAD_SIZE_BYTES` | `10485760` | Maximum upload size (10 MB). |
| `EXTRACTION_TIMEOUT_SECONDS` | `30` | Hard time limit for one AI extraction. |
| `GEMINI_API_KEY` | *(empty)* | Google Gemini API key. Empty = extraction disabled (manual entry only). |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Gemini model used for extraction (also the default). Older models such as `gemini-2.0-flash` and `gemini-2.5-flash` are no longer available to new API users. |

## Project layout

```
backend/
  apps/            auth_ext, workspaces (+ audit log, seed), parties, invoices, documents,
                   extraction, payments, dashboard, export
  services/        storage and AI-extraction backends (swappable)
  utils/           money (paise), dates (workspace timezone), status engine
frontend/src/      api clients, React Query hooks, pages, shared components
docs/              PROJECT_SPEC, ARCHITECTURE, DATABASE_SCHEMA, DEVELOPMENT_PLAN,
                   REMAINING_ISSUES (known issues and open decisions)
```

Money is stored as integer paise and travels as decimal strings; payment and timing status
are always derived (`backend/utils/status.py`), never stored.

## Known issues

See [`docs/REMAINING_ISSUES.md`](docs/REMAINING_ISSUES.md) for open bugs, gaps and design
decisions worth revisiting.
