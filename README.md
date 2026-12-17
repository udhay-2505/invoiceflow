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
- **Recurring invoices:** weekly, monthly, quarterly or yearly schedules (Invoices →
  Recurring) that generate a pending-review invoice on each date, with pause/resume.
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

## Sending real emails

Out of the box no email leaves your computer: emails are printed to the Django terminal.
**Send Invoice** / **Send Estimate** in the app says so ("Email not configured") instead of
pretending it worked, and downloads the PDF so you can send it from your own email.

InvoiceBook sends email through the [Resend](https://resend.com) HTTP API (no SMTP):

1. Create a Resend account and verify your sending domain (Domains → Add domain, then add
   the DNS records it shows).
2. Create an API key (API Keys → Create).
3. In `backend/.env` (or your host's environment variables, e.g. Railway) set:

   ```
   RESEND_API_KEY=re_...
   DEFAULT_FROM_EMAIL=Your Company <billing@yourdomain.com>
   ```

4. Restart the Django server. **Send Invoice** now sends directly, with the PDF attached.

`DEFAULT_FROM_EMAIL` must be on the domain you verified; Resend rejects other senders. For
a quick test before verifying a domain, `onboarding@resend.dev` works, but only to your own
Resend account's email address. All emails (invoices, estimates, reminders, invites,
password resets) go through Resend. Links to the online invoice page are only included when
`FRONTEND_URL` is a public address, not `localhost`.

## Online payments (Razorpay)

Off by default. When it is on, the online invoice page (the link in invoice emails) shows a
**Pay Now** button for unpaid receivable INR invoices; the client pays in Razorpay's own
window and the payment is recorded automatically.

1. In the Razorpay Dashboard (start in **Test mode**) create an API key.
2. Under **Webhooks** add `https://<public address of the backend>/api/webhooks/razorpay/`
   with the `payment.captured` event and a secret of your choice.
3. In `backend/.env` set `RAZORPAY_ENABLED=true`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`
   and `RAZORPAY_WEBHOOK_SECRET`, then restart Django. Settings → Online Payments shows
   "Enabled".

Payments are recorded only from the webhook (after its signature is checked), so the backend
must be reachable from the internet: on a local machine use a tunnel such as ngrok and use
its URL in step 2. Only the key id is ever sent to the browser.

## Expenses

**Expenses** (top bar) records business costs: title, category, amount + tax (the total is
calculated for you), date, payment method, vendor and GSTIN, and whether it's billable to a
client. Attach receipts (PDF/JPG/PNG/WebP, up to 10 MB) on an expense's page. The dashboard
shows this month's expenses against last month and the top category.

## Recurring invoices and scheduled jobs

Invoices → **Recurring** sets up an invoice once (party, line items, how often, start and
optional end date). Each occurrence becomes a **pending-review** invoice, listed under
*Needs review* on that page, which you check and confirm like any other. Pause or resume a
schedule with its switch; resuming skips the dates missed while paused.

Invoices are generated by a management command, which has to run **once a day**:

```bash
cd backend
python manage.py generate_recurring_invoices            # --dry-run to preview
```

It is safe to run more often or twice (an occurrence is never generated twice) and catches
up missed days. Schedule it with the other daily jobs:

| Command | What it does |
|---|---|
| `generate_recurring_invoices` | creates the invoices of recurring schedules that are due |
| `send_reminders` | emails payment reminders for receivables |
| `cleanup_pending` | deletes uploads left unreviewed for 24 hours (never generated invoices) |

- **Linux cron** (server time; 00:15 every day):
  `15 0 * * * cd /path/to/invoiceflow/backend && ../venv/bin/python manage.py generate_recurring_invoices`
- **Railway**: add a second service from the same repo, set its **Cron Schedule** to
  `15 0 * * *` (UTC) and its start command to
  `cd backend && DJANGO_SETTINGS_MODULE=invoiceflow.settings.production /opt/venv/bin/python manage.py generate_recurring_invoices`,
  with the same environment variables as the web service (at least `DATABASE_URL`,
  `SECRET_KEY` and `DJANGO_SETTINGS_MODULE`). A cron service runs the command and exits.
- **Windows** (development): Task Scheduler, daily, running
  `venv\Scripts\python.exe backend\manage.py generate_recurring_invoices`.

## Team members and roles

Settings → **Team**: the workspace owner invites people by email (the link is valid for 7
days) as **Admin** (everything except managing the team) or **Member** (view only). Owners
change roles and remove people there. Someone who belongs to several workspaces gets a
workspace switcher in the top bar. Without an email server, the Team page shows the
invitation link to copy and send yourself.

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
| `EMAIL_HOST` / `EMAIL_PORT` / `EMAIL_USE_TLS` | `smtp.gmail.com` / `587` / `true` | SMTP server for outgoing email. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | *(empty)* | SMTP login (Gmail: your address + an app password). Both set = real sending. |
| `EMAIL_BACKEND` | *(auto)* | Optional override; by default SMTP when the login is set, otherwise console (print only). |
| `DEFAULT_FROM_EMAIL` / `DEFAULT_FROM_NAME` | your address / your company | Sender shown on emails (defaults to `EMAIL_HOST_USER` / InvoiceFlow). |
| `RAZORPAY_ENABLED` | `False` | Turns online payments on (also needs the two keys below). |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | *(empty)* | Razorpay API key; only the key id reaches the browser. |
| `RAZORPAY_WEBHOOK_SECRET` | *(empty)* | Secret set on the Razorpay webhook; webhooks with a wrong signature are rejected. |
| `FRONTEND_URL` | `http://localhost:5173` | Public address of the app; portal links go into emails only when it isn't localhost. |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Gemini model used for extraction (also the default). Older models such as `gemini-2.0-flash` and `gemini-2.5-flash` are no longer available to new API users. |

## Project layout

```
backend/
  apps/            auth_ext, workspaces (+ audit log, seed), parties, invoices, documents,
                   extraction, payments, dashboard, export
  services/        storage and AI-extraction backends (swappable)
  utils/           money (paise), dates (workspace timezone), status engine
frontend/src/      api clients, React Query hooks, pages, shared components
legal/            privacy policy, terms, security page, in-app disclaimers
```

Money is stored as integer paise and travels as decimal strings; payment and timing status
are always derived (`backend/utils/status.py`), never stored.

# Legal — InvoiceBook

This folder contains all legal, compliance and security documents for InvoiceBook.

---

## Files

| File | Purpose | Where it goes |
|---|---|---|
| `privacy-policy.md` | DPDP Act 2023-compliant privacy policy | `/privacy-policy` page |
| `terms-of-service.md` | Full T&C for paid SaaS users | `/terms` page |
| `security.md` | Security practices and responsible disclosure | `/security` page |
| `disclaimers.md` | Every in-app disclaimer and notice, verbatim | Copy into frontend components |

---

## Before Publishing

1. **Have these reviewed by a qualified Indian lawyer** — especially the T&C and Privacy Policy. These are well-drafted starting documents, not a substitute for legal advice.

2. **Update the domain** — replace `invoicebook.in` everywhere once your domain is live.

3. **Update your company details** — add your registered office address when you have one.

4. **Update the Gemini disclosure** once you confirm you're on a paid API key.

5. **Add your hosting provider name** to the Privacy Policy (Section 6, Hosting Provider row) and Security page.

6. **Date** — update "Effective Date" and "Last Updated" when you publish.

---

## Things That Need a Lawyer

- Jurisdiction clause (currently says "courts of India" — your lawyer may want to specify a city)
- If you ever serve EU customers: GDPR addendum required
- If you raise funding or bring on investors: T&C assignment clause needs review
- Refund policy (7-day window is a business decision — confirm with your CA/lawyer)
- Data retention periods (8 years for GST records is correct per Indian law — verify with CA)

---

## Annual Review

Review and re-date all documents at least once a year, or whenever:
- You add a new third-party service that handles user data
- You change your pricing or refund policy
- Indian law changes (DPDP Act rules are still being finalised)
- You expand to serve international customers

---

*Last updated: December 12, 2026*
