/**
 * Excel imports (parties, invoices): template -> preview -> confirm. Preview and confirm
 * both upload the file; confirm re-validates it on the server and applies the choices
 * made for duplicates ({key: 'update'}; anything else is skipped).
 */
import type { ApiSuccess, InvoiceDirection, PartyType } from "../types/api";
import { api } from "./client";
import { download } from "./exports";

export type ImportKind = "parties" | "invoices";
export type RowStatus = "new" | "duplicate" | "error";
export type Decision = "skip" | "update";

const BASE: Record<ImportKind, string> = {
  parties: "/parties/import",
  invoices: "/invoices/import",
};

export interface ImportCounts {
  new: number;
  duplicate: number;
  error: number;
}

export interface PartyImportRow {
  row: number;
  status: RowStatus;
  values: {
    name: string;
    gstin: string;
    pan: string;
    email: string;
    phone: string;
    address: string;
    type: PartyType | "";
  };
  /** column -> message */
  errors: Record<string, string>;
  warnings: string[];
  match: {
    id: string;
    name: string;
    gstin: string;
    is_archived: boolean;
  } | null;
}

export interface PartyImportPreview {
  rows: PartyImportRow[];
  counts: ImportCounts;
  sample_rows: number[];
}

export interface InvoiceImportLine {
  row: number;
  description: string;
  hsn_sac: string;
  quantity: string;
  unit_price: string;
  tax_percent: string;
  tax_type: string;
  line_total: string | null;
}

export interface InvoiceImportEntry {
  /** The invoice number, or "(row N)" for a row without one. Decisions are keyed by it. */
  key: string;
  invoice_number: string;
  status: RowStatus;
  rows: number[];
  party: { id: string; name: string } | null;
  party_name: string;
  invoice_date: string | null;
  due_date: string | null;
  direction: InvoiceDirection;
  lines: InvoiceImportLine[];
  total: string | null;
  amount_paid: string | null;
  payment_status: "paid" | "partially_paid" | "unpaid" | null;
  errors: { row: number; column: string; message: string }[];
  warnings: string[];
  match: {
    id: string;
    invoice_number: string;
    total: string | null;
    amount_paid: string;
    can_update: boolean;
    reason: string | null;
  } | null;
}

export interface InvoiceImportPreview {
  invoices: InvoiceImportEntry[];
  counts: ImportCounts;
  row_count: number;
  sample_rows: number[];
}

export interface ImportSummary {
  created: number;
  updated: number;
  skipped: number;
  errors: number;
}

export function downloadImportTemplate(kind: ImportKind) {
  return download(`${BASE[kind]}/template/`, {}, `${kind}_template.xlsx`);
}

export async function previewImport<T>(
  kind: ImportKind,
  file: File,
): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const { data } = await api.post<ApiSuccess<T>>(
    `${BASE[kind]}/preview/`,
    form,
  );
  return data.data;
}

export async function confirmImport(
  kind: ImportKind,
  file: File,
  decisions: Record<string, Decision>,
): Promise<ImportSummary> {
  const form = new FormData();
  form.append("file", file);
  form.append("decisions", JSON.stringify(decisions));
  const { data } = await api.post<ApiSuccess<ImportSummary>>(
    `${BASE[kind]}/confirm/`,
    form,
  );
  return data.data;
}
