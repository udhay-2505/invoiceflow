# Security

**Product:** InvoiceBook  
**Last Updated:** December 12, 2026

---

We take the security of your business data seriously. This page describes how InvoiceBook protects your data and what you can do to keep your account secure.

---

## Data in Transit

All communication between your browser and InvoiceBook servers is encrypted using **TLS 1.2 or higher (HTTPS)**. Plain HTTP connections are automatically redirected to HTTPS. We do not support unencrypted connections.

---

## Data at Rest

Your data is stored on servers located in **India**. Database data and uploaded files are protected by the security controls of our hosting infrastructure.

---

## Passwords

- Passwords are hashed using **bcrypt** with a strong cost factor before storage
- We never store your plain-text password and cannot read it
- If you forget your password, it must be reset — it cannot be recovered
- Password reset links expire after **1 hour**
- We recommend using a unique, strong password and a password manager

---

## Sessions and Cookies

- Session cookies are **HTTP-only** (not accessible to JavaScript) and **Secure** (HTTPS only)
- Sessions expire after **30 days of inactivity**
- All API endpoints are protected against **Cross-Site Request Forgery (CSRF)**
- We recommend logging out when using shared or public computers

---

## Workspace Isolation

- Every piece of data belongs to exactly one workspace
- It is architecturally impossible for one user to access another workspace's data
- Every API request is validated against your active workspace
- Cross-workspace access attempts return an error

---

## File Uploads

- Uploaded files are validated for **MIME type** (checked server-side, not just the file extension) and size (10 MB limit)
- Accepted file types: PDF, JPEG, PNG, WebP
- Files are stored with unpredictable paths and are not publicly accessible
- Uploaded files are accessible only to users within your workspace

---

## Audit Log

- Every action taken in your workspace — by you or any invited team member — is recorded in an **immutable audit log**
- Audit log entries cannot be edited or deleted, by anyone (including us)
- The log never contains passwords, tokens, session keys or raw API responses
- Only workspace Owners and Admins can view the audit log

---

## Third-Party Services

InvoiceBook uses the following third-party services that handle your data:

| Service | Purpose | Data Shared |
|---|---|---|
| **Google Gemini API** | AI invoice extraction and AI consultant | Invoice documents, financial summaries |
| **Razorpay** | Payment processing | Invoice amount, payer email; card details never reach us |
| **Email / SMTP** | Sending invoices and notifications | Recipient email, your business name, PDF attachment |
| **Hosting Provider** | Server infrastructure | All stored data (India region) |

We do not use advertising networks, analytics trackers or marketing platforms that receive your business data.

---

## AI Features and Data

The AI invoice extraction and AI Business Consultant features send data to **Google Gemini API**. Specifically:

- **Extraction:** Your uploaded invoice documents (PDF/image files) are sent to Gemini for processing
- **AI Consultant:** A financial summary of your workspace (amounts, invoice counts, party names) is sent with each question

**What this means for you:**
- If you are using InvoiceBook on Google's **paid API tier**, Google does not use your prompts to train its models
- On the **free tier**, Google's terms may allow use of prompts for model improvement — we strongly recommend a paid key before onboarding real customers
- You can disable the AI Consultant entirely (`AI_CONSULTANT_ENABLED=False`)

---

## Razorpay Payments

- InvoiceBook never sees or stores your card number, CVV, UPI PIN or bank credentials
- Payment data is handled entirely by Razorpay on their PCI-DSS compliant infrastructure
- InvoiceBook stores only the Razorpay payment ID and status after a successful payment

---

## Portal Links

- Invoice and estimate portal links are **cryptographically signed** using Django's TimestampSigner
- Portal links are valid for **30 days** and expire automatically
- Expired links return a clear error — they cannot be used after expiry
- Portal pages are **read-only** — no account is created, no data can be modified
- Treat portal links like a document you share: anyone with the link can view the invoice

---

## What You Can Do to Stay Secure

- Use a **strong, unique password** for InvoiceBook
- **Log out** when using shared computers
- Only invite **trusted team members** to your workspace — they will have access to all your business data
- Review the **audit log** regularly for unexpected activity
- Keep your **email account secure** — it is used for password resets and important notifications
- Do not share your **portal links** publicly or on social media

---

## Responsible Disclosure

If you discover a security vulnerability in InvoiceBook, please report it to us **privately** before disclosing it publicly. We are committed to addressing valid security reports promptly.

**Contact:** legal@invoiceone.com  
**Subject:** `[Security Vulnerability] Brief description`

Please include:
- A description of the vulnerability
- Steps to reproduce it
- The potential impact

We will acknowledge your report within **48 hours** and provide a timeline for resolution. We ask that you give us a reasonable time to fix the issue before public disclosure.

We do not currently offer a bug bounty programme, but we genuinely appreciate responsible disclosure.

---

## Incident Response

In the event of a confirmed data breach:

- We will notify affected users by email as quickly as possible
- We will notify the relevant authority as required under the DPDP Act, 2023
- We will publish a summary of what happened, what data was affected and what steps we took

---

## Contact

For security questions or concerns:

**Email:** legal@invoiceone.com  
**Website:** invoicebook.in

---

*This security page was last updated on December 12, 2026.*
