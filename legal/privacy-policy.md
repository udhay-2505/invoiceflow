# Privacy Policy

**Product:** InvoiceBook  
**Effective Date:** December 12, 2026  
**Last Updated:** December 12, 2026

---

## 1. Introduction

InvoiceBook ("we," "us," or "our") is committed to protecting your personal data. This Privacy Policy explains how we collect, use, store, share and protect your information when you use InvoiceBook ("the Service") at invoicebook.in.

This policy is drafted in compliance with the **Digital Personal Data Protection Act, 2023 (DPDP Act)** of India.

By using InvoiceBook, you agree to the collection and use of information as described in this policy.

---

## 2. Who We Are

InvoiceBook is a cloud-based invoice and financial management platform for small businesses in India.

**Data Fiduciary (Controller):**  
InvoiceBook  
India  
Email: legal@invoiceone.com

---

## 3. What Data We Collect

### 3.1 Account Data
- Full name and email address
- Password (stored as a one-way cryptographic hash — never readable by us)
- Profile information you provide

### 3.2 Business Data
- Company name, address, GSTIN, PAN
- Logo and branding assets you upload
- Invoice and estimate data (amounts, dates, line items, parties)
- Payment records
- Expense records and receipts
- Client and vendor contact information (names, emails, phone numbers, addresses, GSTINs)

### 3.3 Document Data
- Invoice files and receipts you upload for AI extraction (PDF, JPG, PNG)
- These documents may contain third-party personal data (your clients' and vendors' details)

### 3.4 Usage Data
- IP address, browser type, device information
- Pages visited, actions taken within the app
- Audit log entries (all actions in your workspace)
- Session information

### 3.5 Payment Data
- Subscription payment details are processed by Razorpay. We do not store your card number, CVV or bank account credentials. We only store your Razorpay customer ID and subscription status.

---

## 4. How We Use Your Data

We use your data to:

- Provide and operate the InvoiceBook service
- Process invoices, payments and financial reports
- Send invoices, estimates and reminders to your clients on your behalf
- Generate AI-powered insights using Google Gemini API (see Section 6)
- Send you service emails (account verification, password reset, billing receipts)
- Maintain security audit logs of your workspace
- Improve the reliability and features of the service
- Comply with legal obligations under Indian law

We do **not** use your business data to train our own AI models. We do **not** sell your data to any third party.

---

## 5. Legal Basis for Processing

Under the DPDP Act, 2023, we process your personal data on the following grounds:

- **Consent:** You provide consent when you create an account and agree to these terms.
- **Contractual necessity:** Processing required to deliver the subscription service you have paid for.
- **Legitimate interests:** Security monitoring, fraud prevention and service improvement.
- **Legal obligation:** Retaining records as required by Indian law (GST, Income Tax).

---

## 6. Third-Party Services

We share data with the following third-party services to operate InvoiceBook. By using InvoiceBook, you acknowledge and consent to this sharing.

### 6.1 Google Gemini API (Alphabet Inc.)
**Purpose:** AI invoice extraction and AI Business Consultant feature  
**Data shared:** Uploaded invoice documents (PDFs, images) and financial summaries of your workspace  
**Important:** Your invoice documents and financial data are transmitted to Google's servers for AI processing. If you are on Google's paid API tier, Google does not use this data to train its models. We strongly recommend using a paid API key. On the free tier, Google's terms may allow use of prompts for model improvement.  
**You can disable this:** Set `AI_CONSULTANT_ENABLED=False` in settings. Extraction can also be disabled. Contact legal@invoiceone.com to request data not be sent to Gemini.  
**Google's Privacy Policy:** https://policies.google.com/privacy

### 6.2 Razorpay Financial Solutions Pvt. Ltd.
**Purpose:** Processing online payments from your clients and your subscription billing  
**Data shared:** Invoice amount, currency, your business name, payer email  
**Card/bank details:** Never seen or stored by InvoiceBook — handled entirely by Razorpay  
**Razorpay's Privacy Policy:** https://razorpay.com/privacy/

### 6.3 Email / SMTP Provider
**Purpose:** Delivering invoice emails, reminders and account emails  
**Data shared:** Recipient email address, your name and business name, invoice PDF attachment  
**Provider:** Configured per deployment (Gmail SMTP or SendGrid)

### 6.4 Hosting Provider
**Purpose:** Server infrastructure and data storage  
**Location:** India  
**Data stored:** All account, business and document data

---

## 7. Data Retention

| Data Type | Retention Period |
|---|---|
| Account and business data | As long as your account is active |
| Uploaded invoice documents | As long as your account is active |
| Audit logs | As long as your account is active |
| Payment records | 8 years (GST and Income Tax compliance) |
| Session data | 30 days of inactivity |
| Deleted account data | Purged within 30 days of deletion |
| Backups | Retained for up to 90 days after deletion |

We may retain anonymised, aggregated data (e.g., total number of invoices processed) indefinitely for service improvement. This data cannot identify you.

---

## 8. Your Rights Under the DPDP Act, 2023

As a Data Principal (user), you have the following rights:

- **Right to Access:** Request a copy of your personal data we hold.
- **Right to Correction:** Request correction of inaccurate or incomplete data.
- **Right to Erasure:** Request deletion of your personal data, subject to legal retention requirements.
- **Right to Grievance Redressal:** Lodge a complaint if your rights are not honoured.
- **Right to Withdraw Consent:** You may withdraw consent at any time, which will result in account termination.
- **Right to Nominate:** Nominate a person to exercise your rights in the event of your death or incapacity.

To exercise any of these rights, email: **legal@invoiceone.com**

We will respond within **30 days**.

---

## 9. Data Security

We implement the following security measures:

- All data transmitted between your browser and our servers is encrypted using **TLS (HTTPS)**
- Passwords are hashed using **bcrypt** — we cannot read your password
- Session cookies are **HTTP-only and Secure**
- File uploads are validated for type and size server-side
- Workspace data is strictly isolated — no cross-workspace access is possible
- All actions in your workspace are recorded in an **immutable audit log**
- Portal links are cryptographically signed and expire after 30 days

Despite these measures, no system is 100% secure. In the event of a data breach, we will notify affected users and the relevant authority as required by law.

---

## 10. Cookies

InvoiceBook uses the following cookies:

| Cookie | Purpose | Duration |
|---|---|---|
| `sessionid` | Keeps you logged in | Session / 30 days |
| `csrftoken` | Prevents cross-site request forgery | 1 year |

We do not use advertising cookies or third-party tracking cookies.

---

## 11. Children's Privacy

InvoiceBook is not intended for use by persons under the age of 18. We do not knowingly collect data from minors. If you believe a minor has created an account, please contact us at legal@invoiceone.com and we will delete it promptly.

---

## 12. Changes to This Policy

We may update this Privacy Policy from time to time. When we make significant changes, we will notify you by email and display a notice within the app at least 15 days before the change takes effect.

Continued use of InvoiceBook after the effective date constitutes acceptance of the updated policy.

---

## 13. Contact & Grievance Officer

For privacy-related questions, requests or complaints:

**Grievance Officer**  
InvoiceBook  
Email: legal@invoiceone.com  
Response time: Within 30 days

---

*This Privacy Policy was last updated on December 12, 2026.*
