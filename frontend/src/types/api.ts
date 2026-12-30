/** Response shapes shared by every endpoint (ARCHITECTURE.md section 10). */

export interface ApiSuccess<T> {
  data: T
}

export interface PageMeta {
  total: number
  page: number
  page_size: number
}

export interface ApiPage<T> {
  data: T[]
  meta: PageMeta
}

export interface ApiErrorBody {
  error: {
    message: string
    code: string
    fields?: Record<string, string[]>
  }
}

export interface HealthResponse {
  status: 'ok'
}

export interface Workspace {
  id: string
  name: string
  legal_name: string
  gstin: string
  /** The structured address as one display string. */
  address: string
  default_currency: string
  default_payment_terms_days: number | null
  default_tax_rate_bps: number
  timezone: string
  reminder_window_days: number
}

export interface User {
  id: string
  email: string
  name: string
  phone: string
  /** False until the address is proven (verification link, Google, invite or password reset). */
  email_verified: boolean
  /** Role in the ACTIVE workspace (Phase 15). UI hint only: the server enforces roles. */
  role: WorkspaceRole
  /** The active workspace (session). */
  workspace: Workspace
  /** Server-side feature flags (Phase 17E). */
  features?: { ai_consultant: boolean }
}

// --- Phase 15: team -------------------------------------------------------------------------

export type WorkspaceRole = 'owner' | 'admin' | 'member'

/** GET /api/workspaces/ */
export interface WorkspaceSummary {
  id: string
  name: string
  role: WorkspaceRole
  is_active: boolean
}

export interface TeamMember {
  /** Membership id (used for role change / removal). */
  id: string
  user_id: string
  name: string
  email: string
  role: WorkspaceRole
  joined_at: string
  is_you: boolean
}

export interface TeamInvitation {
  id: string
  email: string
  role: 'admin' | 'member'
  status: 'pending' | 'expired'
  invited_by: string | null
  created_at: string
}

/** GET /api/workspaces/members/ */
export interface TeamListing {
  members: TeamMember[]
  invitations: TeamInvitation[]
}

/** POST /api/workspaces/invitations/ (and …/resend/) */
export interface InvitationSendResult {
  invitation: TeamInvitation
  email_sent: boolean
  /** Only when the email couldn't be sent: the owner can pass the link on. */
  accept_url?: string
}

/** GET /api/accept-invite/{token}/ */
export interface InvitationPreview {
  workspace_name: string
  inviter_name: string | null
  role: 'admin' | 'member'
  email: string
}

export type PartyType = 'customer' | 'supplier' | 'both' | 'other'
export type CustomFieldType = 'text' | 'number' | 'date' | 'dropdown'
/** Extra validation on a custom field; '' = none. text: pan/gstin/email/phone, number: amount/integer. */
export type CustomFieldFormat = '' | 'pan' | 'gstin' | 'email' | 'phone' | 'amount' | 'integer'

export interface CustomFieldDefinition {
  id: string
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  dropdown_options: string[] | null
  is_required: boolean
  sort_order: number
  created_at: string
  updated_at: string
}

export interface CustomFieldValue {
  id: string
  definition_id: string
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  value_text: string
}

export interface Party {
  id: string
  type: PartyType
  /** Free-text label when type is 'other' (e.g. "Transporter"); '' otherwise. */
  custom_type: string
  display_name: string
  company_name: string
  contact_person: string
  email: string
  phone: string
  billing_address: string
  gstin: string
  /** 10 characters; '' when not known. */
  pan: string
  bank_account_number: string
  notes: string
  is_archived: boolean
  /** Phase 13: automated reminders stopped (by the party's unsubscribe link or by you). */
  reminder_opt_out: boolean
  reminder_opt_out_at: string | null
  /** App path of the active client portal link, or null. */
  portal_url: string | null
  portal_token_created_at: string | null
  custom_values: CustomFieldValue[]
  /** Single-party responses only: latest 10 confirmed invoices, newest first. */
  invoices?: PartyInvoice[]
  /** Single-party responses only: totals over all the party's confirmed invoices. */
  payment_summary?: PartyPaymentSummary
  created_at: string
  updated_at: string
}

export interface PartyInvoice {
  id: string
  invoice_number: string | null
  invoice_date: string | null
  due_date: string | null
  total: string | null
  direction: 'incoming' | 'outgoing'
  payment_status: 'unpaid' | 'partially_paid' | 'paid' | null
  timing_status: 'no_due_date' | 'overdue' | 'due_soon' | 'not_due' | null
  display_badge: 'paid' | 'overdue' | 'partially_paid' | 'unpaid' | null
}

export interface PartyPaymentSummary {
  total_paid: string
  total_outstanding: string
  invoice_count: number
  payment_count: number
}

export type InvoiceDirection = 'incoming' | 'outgoing'
export type ReviewStatus = 'pending_review' | 'confirmed'
export type PaymentStatus = 'unpaid' | 'partially_paid' | 'paid'
export type TimingStatus = 'no_due_date' | 'overdue' | 'due_soon' | 'not_due'
export type DisplayBadge = 'paid' | 'overdue' | 'partially_paid' | 'unpaid'

export interface InvoiceDocument {
  id: string
  original_filename: string
  mime_type: string
  size_bytes: number
  created_at: string
  /** Authenticated streaming URL (inline); append ?download=1 to download. */
  file_url: string
}

/** Amounts are decimal strings ("1234.50"); status fields are null until a total exists. */
export interface Invoice {
  id: string
  direction: InvoiceDirection
  invoice_number: string | null
  invoice_date: string | null
  due_date: string | null
  currency: string
  description: string
  subtotal: string | null
  discount: string | null
  tax_amount: string | null
  total: string | null
  review_status: ReviewStatus
  is_duplicate_flag: boolean
  /** Hidden from the main list; confirmed invoices only. */
  is_archived: boolean
  /** When the invoice was last emailed to the party (Phase 12). */
  email_sent_at: string | null
  party: { id: string; display_name: string; email: string } | null
  documents: InvoiceDocument[]
  payment_status: PaymentStatus | null
  timing_status: TimingStatus | null
  display_badge: DisplayBadge | null
  amount_paid: string | null
  outstanding: string | null
  overpaid: string | null
  /** Detail only: lines of a manually created invoice (empty for uploaded ones). */
  line_items?: InvoiceLineItem[]
  /** 'shipping' when the invoice has shipping details. */
  invoice_type?: 'standard' | 'shipping'
  /** The number as printed: "IMP/26-27/045" for a shipping invoice with a prefix. */
  display_number?: string | null
  /** Detail only; null for a standard invoice. */
  shipping_details?: ShippingDetails | null
  /** From the workspace's and party's GSTINs; null without a party. */
  suggested_tax_type?: 'igst' | 'cgst_sgst' | null
  /** False when suggested_tax_type is only the IGST fallback (a GSTIN missing/invalid). */
  tax_type_auto_detected?: boolean
  /** Detail only: CGST/SGST/IGST totals derived from the lines (zero without lines). */
  gst_summary?: { cgst: string; sgst: string; igst: string }
  /** Detail only. */
  days_until_due?: number | null
  days_overdue?: number | null
  created_at: string
  updated_at: string
}

export interface ConfirmedInvoice extends Invoice {
  duplicate_warning: boolean
  duplicate_invoice_ids: string[]
}

export interface UploadResult {
  document_id: string
  invoice_id: string
  direction: InvoiceDirection
}

export type ExtractionFieldName =
  | 'party_name'
  | 'party_gstin'
  | 'party_address'
  | 'invoice_number'
  | 'invoice_date'
  | 'due_date'
  | 'subtotal'
  | 'discount'
  | 'tax_amount'
  | 'total'
  | 'currency'

export type Confidence = 'high' | 'medium' | 'low'

export interface ExtractionField {
  value: string | null
  confidence: Confidence
}

export interface ExtractionNote {
  field: ExtractionFieldName
  code: string
  message: string
}

export interface ExtractionValidation {
  matched_party_id: string | null
  currency_mismatch: boolean
  due_date_before_invoice_date: boolean
  duplicate_check: { is_duplicate: boolean; matching_invoice_id: string | null }
  notes: ExtractionNote[]
}

export interface Extraction {
  status: 'success' | 'partial' | 'failed'
  fields: Record<ExtractionFieldName, ExtractionField>
  validation: ExtractionValidation
  model_used: string
  /** Why it failed (status 'failed' only): a stable code and a message to show. */
  error: { code: string; message: string } | null
  extracted_at: string
  user_confirmed_at: string | null
}

export interface ExtractionResponse {
  extraction: Extraction
  invoice: Invoice
}

export type PaymentMethod = 'cash' | 'upi' | 'bank_transfer' | 'card' | 'cheque' | 'other' | 'online'

/** Derived, never stored. Decimal strings; outstanding is floored at 0. */
export interface Balance {
  amount_paid: string | null
  outstanding: string | null
  overpaid: string | null
}

export interface Payment {
  id: string
  invoice_id: string
  amount: string
  payment_date: string
  method: PaymentMethod
  reference: string
  notes: string
  is_overpayment_confirmed: boolean
  idempotency_key: string
  documents: InvoiceDocument[]
  created_at: string
  updated_at: string
}

export interface PaymentList {
  payments: Payment[]
  balance: Balance
}

export interface PaymentResult {
  payment: Payment
  balance: Balance
  warning?: 'duplicate_payment'
}

export interface DashboardSummary {
  receivables: { total_invoiced: string; total_received: string; outstanding: string }
  payables: { total_invoiced: string; total_paid: string; outstanding: string }
  overdue: {
    incoming_count: number
    incoming_amount: string
    outgoing_count: number
    outgoing_amount: string
  }
  due_soon: { incoming_count: number; outgoing_count: number }
  invoices_this_month: number
}

export type ChartView = 'weekly' | 'monthly' | 'yearly'

export interface ActivityChart {
  view: ChartView
  period: number
  period_label: string
  start_date: string
  end_date: string
  labels: string[]
  /** Decimal strings, one per label; incoming payments (money in). */
  income: string[]
  /** Decimal strings, one per label; outgoing payments (money out). */
  expense: string[]
}

export interface DeadlineAlert {
  id: string
  invoice_number: string | null
  party: { id: string; display_name: string } | null
  direction: InvoiceDirection
  due_date: string
  total: string
  outstanding: string
  payment_status: 'unpaid' | 'partially_paid'
  timing_status: 'overdue' | 'due_soon'
  days_overdue: number | null
  days_until_due: number | null
}

export interface RecentPayment {
  id: string
  amount: string
  payment_date: string
  method: PaymentMethod
  invoice: { id: string; invoice_number: string | null; direction: InvoiceDirection }
  party: { id: string; display_name: string } | null
  created_at: string
}

export interface AuditLogEntry {
  id: string
  entity_type: string
  entity_id: string
  action: string
  /** "System" when the acting user no longer exists. */
  actor_name: string
  changes: Record<string, unknown> | null
  created_at: string
  /** For payment entries: the payment's invoice (null if unknown or not a payment). */
  invoice_id: string | null
}

/** GET /api/audit-log/ — DRF page-number pagination. */
export interface AuditLogPage {
  count: number
  next: string | null
  previous: string | null
  results: AuditLogEntry[]
}

/** Catalog item. unit_price is a decimal string; GST is in basis points (1800 = 18%). */
export interface Item {
  id: string
  name: string
  description: string
  unit_price: string
  hsn_code: string
  gst_rate_bps: number
  /** Display only, e.g. "18.00". */
  gst_rate_percent: string
  unit: string
  is_active: boolean
  created_at: string
  updated_at: string
}

/** A stored invoice line. Amounts are computed by the server. */
/** Shipping invoice details (an invoice with these is a "shipping" invoice). */
export interface ShippingDetails {
  consignee_name: string
  consignee_address: string
  consignee_gstin: string
  consignee_state: string
  consignee_state_code: string
  port: string
  vessel_flight: string
  weight: string
  containers_count: string
  cargo_description: string
  be_number: string
  bl_number: string
  doc_number: string
  transport_from: string
  transport_to: string
  container_numbers: string[]
  invoice_number_prefix: string
  state: string
  state_code: string
  signatory_name: string
  signatory_designation: string
  jurisdiction: string
  bank_account_name: string
  bank_account_number: string
  bank_account_type: string
  bank_ifsc: string
  bank_address: string
  /** Derived on the server. */
  financial_year: string
  /** Derived: rupees added to reach a whole-rupee total, e.g. "-0.40". */
  roundoff_amount: string
}

export interface InvoiceLineItem {
  id: string
  item_id: string | null
  description: string
  quantity: string
  unit_price: string
  tax_rate_bps: number
  discount_bps: number
  subtotal: string
  discount: string
  tax_amount: string
  line_total: string
  /** Invoice and recurring lines only (estimates have no GST split). */
  hsn_sac_code?: string
  tax_type?: 'igst' | 'cgst_sgst'
  /** Derived on the server: rates as percent strings ("9"), amounts as decimals. */
  cgst_rate?: string
  sgst_rate?: string
  igst_rate?: string
  cgst_amount?: string
  sgst_amount?: string
  igst_amount?: string
}

/** Derived on the server from what happened (never stored). */
export type EstimateStatus = 'draft' | 'sent' | 'accepted' | 'rejected' | 'expired' | 'converted'

export interface EstimateListRow {
  id: string
  estimate_number: string
  party: { id: string; display_name: string; email: string } | null
  estimate_date: string
  valid_until: string | null
  currency: string
  total: string
  status: EstimateStatus
  converted_invoice_id: string | null
  created_at: string
}

export interface Estimate extends EstimateListRow {
  subtotal: string
  discount: string
  tax_amount: string
  notes: string
  terms: string
  sent_at: string | null
  accepted_at: string | null
  rejected_at: string | null
  /** App path of the public portal page, once sent. */
  share_url: string | null
  converted_invoice: { id: string; invoice_number: string | null } | null
  line_items: InvoiceLineItem[]
  updated_at: string
}

/** What the public portal returns: no internal ids. */
export interface PortalEstimate {
  estimate_number: string
  estimate_date: string
  valid_until: string | null
  status: EstimateStatus
  currency: string
  party_name: string | null
  business: {
    name: string
    legal_name: string
    address: string
    gstin: string
    pan: string
    phone: string
    email: string
    website: string
    logo_url: string | null
  }
  line_items: Omit<InvoiceLineItem, 'id' | 'item_id'>[]
  subtotal: string
  discount: string
  tax_amount: string
  total: string
  notes: string
  terms: string
}

/** GET/PUT /api/workspace/settings/ (Phase 11). */
export interface WorkspaceSettings {
  id: string
  name: string
  legal_name: string
  gstin: string
  pan: string
  timezone: string
  address_line1: string
  address_line2: string
  city: string
  state: string
  pincode: string
  country: string
  phone: string
  email: string
  website: string
  invoice_prefix: string
  bill_prefix: string
  est_prefix: string
  next_invoice_number: number
  next_bill_number: number
  next_estimate_number: number
  default_currency: string
  /** null = no default; 0 = due on receipt; N = net N days. */
  default_payment_terms_days: number | null
  default_tax_rate_bps: number
  reminder_window_days: number
  /** Invoice settings (letterhead) on invoice/estimate PDFs. Blank contact fields fall back to the profile's. */
  letterhead_tagline: string
  letterhead_address: string
  letterhead_phone: string
  letterhead_email: string
  letterhead_website: string
  /** Accent color, #rrggbb (default #1a56db). */
  letterhead_color: string
  letterhead_footer: string
  /** Bank details: prefilled into new shipping invoices (each keeps its own copy). */
  bank_account_name: string
  bank_account_number: string
  bank_account_type: string
  bank_ifsc: string
  bank_address: string
  /** Printed on shipping invoice PDFs; blank prints none. */
  terms_and_conditions: string
  /** Authenticated URL (versioned), or null when there's no logo. */
  logo_url: string | null
  /** True when emails are really sent (Resend key set), not just printed to the terminal. */
  email_configured: boolean
  /** Online payments (Phase 14): enabled on the server (flag + keys). */
  razorpay_enabled: boolean
  /** The PUBLIC key id, masked (e.g. rzp_test_••••1234); null when disabled. */
  razorpay_key_id_masked: string | null
}

/** POST /api/invoice-portal/{token}/razorpay-order/ (and /api/invoices/{id}/razorpay-order/) */
export interface RazorpayOrderDetails {
  razorpay_order_id: string
  /** Integer paise: Razorpay Checkout takes the amount in paise. */
  amount_paise: number
  amount: string
  currency: string
  /** Public key id only; the secret never reaches the browser. */
  key_id: string
  prefill_email?: string | null
}

/** What Razorpay Checkout passes to its success handler. */
export interface RazorpayPaymentResponse {
  razorpay_order_id: string
  razorpay_payment_id: string
  razorpay_signature: string
}

/** Answer to Checkout's success callback. recorded=false: Razorpay hasn't confirmed the
 *  capture yet; the webhook records the payment shortly. */
export interface CheckoutVerification {
  status: 'verified'
  recorded: boolean
}

export interface TaxRate {
  id: string
  name: string
  rate_bps: number
  is_default: boolean
  is_active: boolean
  created_at: string
  updated_at: string
}

/** GET /api/invoices/{id}/email-log/ */
export interface EmailLogEntry {
  kind: 'invoice' | 'reminder'
  reminder_type: 'due_soon' | 'due_today' | 'overdue' | null
  to: string | null
  /** "Automatic" for scheduled reminders. */
  actor_name: string
  created_at: string
}

export interface SendResult {
  sent_to: string
  sent_at: string
}

/** The sender as a client sees it (Phase 13; no ids). Empty values are null. */
export interface PortalWorkspace {
  name: string
  legal_name: string | null
  logo_url: string | null
  email: string | null
  phone: string | null
  website: string | null
  address: string | null
  gstin: string | null
}

export interface PortalPayment {
  payment_date: string
  amount: string
  method: PaymentMethod
}

/** One invoice as the public portals show it (no internal ids). */
export interface PortalInvoiceDetail {
  invoice_number: string | null
  invoice_date: string | null
  due_date: string | null
  currency: string
  party_name: string | null
  subtotal: string | null
  discount: string | null
  tax_amount: string | null
  total: string | null
  amount_paid: string
  outstanding: string | null
  payment_status: PaymentStatus | null
  timing_status: TimingStatus | null
  days_until_due: number | null
  days_overdue: number | null
  notes: string
  line_items: Omit<InvoiceLineItem, 'id' | 'item_id'>[]
  payments: PortalPayment[]
  pdf_url: string
}

/** GET /api/invoice-portal/{token}/ */
export interface PortalInvoice {
  invoice: PortalInvoiceDetail
  workspace: PortalWorkspace
  /** Phase 14: this invoice can be paid online (Razorpay on, receivable, INR). */
  razorpay_enabled: boolean
}

/** GET /api/client-portal/{token}/ */
export interface ClientPortal {
  party_name: string
  workspace: PortalWorkspace
  summary: { total_invoiced: string; total_paid: string; outstanding: string; overdue_count: number }
  invoices: {
    invoice_number: string | null
    invoice_date: string | null
    due_date: string | null
    currency: string
    total: string
    outstanding: string
    payment_status: PaymentStatus
    timing_status: TimingStatus | null
    portal_url: string
  }[]
}

// --- Phase 16: expenses ---------------------------------------------------------------------

export type ExpenseCategory =
  | 'office_supplies'
  | 'travel'
  | 'meals'
  | 'software'
  | 'utilities'
  | 'rent'
  | 'salaries'
  | 'marketing'
  | 'equipment'
  | 'professional_services'
  | 'taxes'
  | 'other'

export type ExpensePaymentMethod = 'cash' | 'bank_transfer' | 'upi' | 'credit_card' | 'debit_card' | 'cheque' | 'other'

export interface ExpenseReceipt {
  id: string
  file_name: string
  file_size: number
  mime_type: string
  uploaded_at: string
  uploaded_by_name: string | null
  /** Authenticated API path. */
  download_url: string
}

export interface Expense {
  id: string
  title: string
  category: ExpenseCategory
  category_label: string
  /** Decimal strings (stored as paise). total = amount + tax, computed by the server. */
  amount: string
  tax: string
  total: string
  currency: string
  date: string
  payment_method: ExpensePaymentMethod
  vendor_name: string
  vendor_gstin: string
  reference_number: string
  notes: string
  is_billable: boolean
  party: { id: string; name: string } | null
  receipt_count: number
  created_by_name: string | null
  created_at: string
  updated_at: string
}

export interface ExpenseDetail extends Expense {
  receipts: ExpenseReceipt[]
}

export interface ExpenseInput {
  title: string
  category: ExpenseCategory
  amount: string
  tax: string
  date: string
  payment_method: ExpensePaymentMethod
  vendor_name: string
  vendor_gstin: string
  reference_number: string
  notes: string
  is_billable: boolean
  party_id: string | null
}

/** GET /api/expenses/ meta also carries the filtered total. */
export interface ExpenseListMeta {
  total: number
  page: number
  page_size: number
  total_amount: string
}

/** GET /api/expenses/summary/ (decimal strings) */
export interface ExpenseSummary {
  date_from: string
  date_to: string
  period_total: string
  period_count: number
  total_this_month: string
  total_last_month: string
  by_category: { category: ExpenseCategory; label: string; total: string; count: number }[]
  top_vendors: { vendor_name: string; total: string; count: number }[]
}

// --- Recurring invoices -------------------------------------------------------------

export type RecurringFrequency = 'weekly' | 'monthly' | 'quarterly' | 'yearly'
/** Derived on the server from is_active, next_date and end_date (never stored). */
export type RecurringStatus = 'active' | 'paused' | 'ended'

export interface RecurringInvoiceListRow {
  id: string
  party: { id: string; display_name: string; email: string }
  direction: InvoiceDirection
  frequency: RecurringFrequency
  start_date: string
  end_date: string | null
  /** The date the next invoice will be generated. */
  next_date: string
  is_active: boolean
  status: RecurringStatus
  description: string
  currency: string
  /** What each generated invoice comes to, computed from the lines. */
  subtotal: string
  discount: string
  tax_amount: string
  total: string
  created_at: string
  updated_at: string
}

export interface RecurringInvoice extends RecurringInvoiceListRow {
  line_items: InvoiceLineItem[]
}

/** A generated invoice waiting for review. */
export interface PendingGeneratedInvoice {
  id: string
  invoice_number: string | null
  invoice_date: string | null
  direction: InvoiceDirection
  currency: string
  total: string | null
  party: { id: string; display_name: string } | null
  recurring_invoice_id: string | null
  frequency: RecurringFrequency | null
}
