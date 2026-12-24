import { useQueryClient } from "@tanstack/react-query";
import type {
  Decision,
  InvoiceImportEntry,
  InvoiceImportPreview,
  PartyImportPreview,
  RowStatus,
} from "../../api/imports";
import { PARTY_TYPE_LABELS } from "../../pages/parties/labels";
import { formatINRFromDecimal } from "../../utils/money";
import { Badge } from "../ui/Badge";
import { ImportDialog, type PreviewView } from "./ImportDialog";
import { STATUS_LABEL, STATUS_TONE, type StatusFilter } from "./importPlan";

const money = (amount: string | null) =>
  amount ? formatINRFromDecimal(amount) : "—";
const shown = (filter: StatusFilter, status: RowStatus) =>
  filter === "all" || filter === status;
const dmy = (iso: string | null) =>
  iso ? iso.split("-").reverse().join("-") : "—";

function StatusBadge({ status }: { status: RowStatus }) {
  return <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>;
}

function DecisionToggle({
  label,
  value,
  onChange,
  blockedReason,
}: {
  label: string;
  value: Decision;
  onChange: (decision: Decision) => void;
  blockedReason?: string | null;
}) {
  if (blockedReason) {
    return <span className="import-blocked">Skipped: {blockedReason}</span>;
  }
  return (
    <div className="segmented import-decision" role="group" aria-label={label}>
      {(["skip", "update"] as const).map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={value === option}
          onClick={() => onChange(option)}
        >
          {option === "skip" ? "Skip" : "Update"}
        </button>
      ))}
    </div>
  );
}

const PARTY_COLUMN_LABELS: Record<string, string> = {
  name: "Name",
  gstin: "GSTIN",
  pan: "PAN",
  email: "Email",
  phone: "Phone",
  address: "Address",
  city: "City",
  state: "State",
  pincode: "Pincode",
  type: "Party Type",
};

const partyView: PreviewView<PartyImportPreview> = {
  counts: (p) => p.counts,
  sampleRows: (p) => p.sample_rows,
  conflicts: (p) =>
    p.rows
      .filter((r) => r.status === "duplicate")
      .map((r) => ({ key: String(r.row), canUpdate: true })),
  table: ({ preview, decisions, onDecision, filter }) => {
    const rows = preview.rows.filter((r) => shown(filter, r.status));
    return (
      <table className="import-table">
        <thead>
          <tr>
            <th scope="col">Row</th>
            <th scope="col">Status</th>
            <th scope="col">Name</th>
            <th scope="col">GSTIN / PAN</th>
            <th scope="col">Contact</th>
            <th scope="col">Address</th>
            <th scope="col">Type</th>
            <th scope="col">Issues / action</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.row} className={`import-row-${r.status}`}>
              <td className="num">{r.row}</td>
              <td>
                <StatusBadge status={r.status} />
              </td>
              <td>{r.values.name || <span className="muted">—</span>}</td>
              <td className="mono">
                {r.values.gstin || "—"}
                {r.values.pan && (
                  <div className="muted small">{r.values.pan}</div>
                )}
              </td>
              <td>
                {r.values.email || "—"}
                {r.values.phone && (
                  <div className="muted small">{r.values.phone}</div>
                )}
              </td>
              <td className="import-address">{r.values.address || "—"}</td>
              <td>
                {r.values.type ? (
                  PARTY_TYPE_LABELS[r.values.type]
                ) : (
                  <span className="muted">Customer</span>
                )}
              </td>
              <td>
                <div className="import-issues">
                  {Object.entries(r.errors).map(([column, message]) => (
                    <div key={column} className="import-error">
                      <strong>{PARTY_COLUMN_LABELS[column] ?? column}:</strong>{" "}
                      {message}
                    </div>
                  ))}
                  {r.match && (
                    <>
                      <div className="small">
                        Matches <strong>{r.match.name}</strong>
                        {r.match.gstin && ` (${r.match.gstin})`}
                      </div>
                      <DecisionToggle
                        label={`Row ${r.row}: skip or update ${r.match.name}`}
                        value={decisions[String(r.row)] ?? "skip"}
                        onChange={(d) => onDecision(String(r.row), d)}
                      />
                    </>
                  )}
                  {r.warnings.map((w) => (
                    <div key={w} className="import-warning small">
                      {w}
                    </div>
                  ))}
                </div>
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={8} className="muted">
                No rows here.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    );
  },
};

const INVOICE_COLUMN_LABELS: Record<string, string> = {
  invoice_number: "Invoice No",
  invoice_date: "Invoice Date",
  due_date: "Due Date",
  party_name: "Party Name",
  direction: "Direction",
  description: "Description",
  hsn_sac: "HSN/SAC",
  quantity: "Qty",
  unit_price: "Unit Price",
  tax_percent: "Tax %",
  tax_type: "Tax Type",
  status: "Status",
  amount_paid: "Amount Paid",
};
const TAX_TYPE_LABEL: Record<string, string> = {
  igst: "IGST",
  cgst_sgst: "CGST+SGST",
};
const PAYMENT_LABEL = {
  paid: "Paid",
  partially_paid: "Partially paid",
  unpaid: "Unpaid",
} as const;

function InvoiceBlock({
  entry,
  decision,
  onDecision,
}: {
  entry: InvoiceImportEntry;
  decision: Decision;
  onDecision: (d: Decision) => void;
}) {
  const rows =
    entry.rows.length === 1
      ? `Row ${entry.rows[0]}`
      : `Rows ${entry.rows[0]}–${entry.rows.at(-1)}`;
  return (
    <section
      className={`import-invoice import-row-${entry.status}`}
      aria-label={`Invoice ${entry.key}`}
    >
      <header className="import-invoice-head">
        <StatusBadge status={entry.status} />
        <strong className="mono">
          {entry.invoice_number || "(no number)"}
        </strong>
        <span>{entry.party?.name ?? (entry.party_name || "—")}</span>
        <span className="muted small">
          {dmy(entry.invoice_date)}
          {entry.due_date && ` · due ${dmy(entry.due_date)}`} ·{" "}
          {entry.direction === "outgoing" ? "Payable" : "Receivable"}
        </span>
        <span className="import-invoice-total">
          {money(entry.total)}
          {entry.payment_status && (
            <span className="muted small">
              {" "}
              · {PAYMENT_LABEL[entry.payment_status]}
              {entry.amount_paid &&
                entry.payment_status === "partially_paid" &&
                ` (${money(entry.amount_paid)} paid)`}
            </span>
          )}
        </span>
        <span className="muted small">{rows}</span>
      </header>
      <table className="import-table import-lines">
        <thead>
          <tr>
            <th scope="col">Row</th>
            <th scope="col">Description</th>
            <th scope="col">HSN/SAC</th>
            <th scope="col" className="num">
              Qty
            </th>
            <th scope="col" className="num">
              Unit price
            </th>
            <th scope="col" className="num">
              Tax
            </th>
            <th scope="col" className="num">
              Line total
            </th>
          </tr>
        </thead>
        <tbody>
          {entry.lines.map((l) => (
            <tr key={l.row}>
              <td className="num">{l.row}</td>
              <td>{l.description || "—"}</td>
              <td className="mono">{l.hsn_sac || "—"}</td>
              <td className="num">{l.quantity || "—"}</td>
              <td className="num">{l.unit_price || "—"}</td>
              <td className="num">
                {l.tax_percent ? `${l.tax_percent}%` : "—"}
                {l.tax_type && (
                  <div className="muted small">
                    {TAX_TYPE_LABEL[l.tax_type] ?? l.tax_type}
                  </div>
                )}
              </td>
              <td className="num">{money(l.line_total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {(entry.errors.length > 0 ||
        entry.match ||
        entry.warnings.length > 0) && (
        <div className="import-issues">
          {entry.errors.map((e) => (
            <div
              key={`${e.row}-${e.column}-${e.message}`}
              className="import-error"
            >
              <strong>
                Row {e.row} · {INVOICE_COLUMN_LABELS[e.column] ?? e.column}:
              </strong>{" "}
              {e.message}
            </div>
          ))}
          {entry.match && (
            <div className="import-match">
              <span className="small">
                Invoice <strong>{entry.match.invoice_number}</strong> already
                exists ({money(entry.match.total)}
                {entry.match.amount_paid !== "0.00" &&
                  `, ${money(entry.match.amount_paid)} paid`}
                ). Update replaces its line items, dates and party; payments are
                kept.
              </span>
              <DecisionToggle
                label={`Invoice ${entry.key}: skip or update`}
                value={decision}
                onChange={onDecision}
                blockedReason={
                  entry.match.can_update ? null : entry.match.reason
                }
              />
            </div>
          )}
          {entry.warnings.map((w) => (
            <div key={w} className="import-warning small">
              {w}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

const invoiceView: PreviewView<InvoiceImportPreview> = {
  counts: (p) => p.counts,
  sampleRows: (p) => p.sample_rows,
  conflicts: (p) =>
    p.invoices
      .filter((i) => i.status === "duplicate")
      .map((i) => ({ key: i.key, canUpdate: !!i.match?.can_update })),
  table: ({ preview, decisions, onDecision, filter }) => {
    const invoices = preview.invoices.filter((i) => shown(filter, i.status));
    return (
      <div className="import-invoices">
        {invoices.map((entry) => (
          <InvoiceBlock
            key={entry.key}
            entry={entry}
            decision={decisions[entry.key] ?? "skip"}
            onDecision={(d) => onDecision(entry.key, d)}
          />
        ))}
        {invoices.length === 0 && <p className="muted">No invoices here.</p>}
      </div>
    );
  },
};

export function ImportPartiesDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  return (
    <ImportDialog
      kind="parties"
      title="Import parties"
      unit={["party", "parties"]}
      intro={
        <p>
          Add customers and suppliers from Excel. Parties you already have (same
          GSTIN, or same name) are shown as duplicates, and you choose whether
          to skip or update each one.
        </p>
      }
      view={partyView}
      onClose={onClose}
      onImported={() =>
        void queryClient.invalidateQueries({ queryKey: ["parties"] })
      }
    />
  );
}

export function ImportInvoicesDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  return (
    <ImportDialog
      kind="invoices"
      title="Import invoices"
      unit={["invoice", "invoices"]}
      intro={
        <p>
          One row per line item; rows with the same Invoice No become one
          invoice. Each party must already exist (import parties first). Amount
          Paid is recorded as a payment, so the status follows from it.
        </p>
      }
      view={invoiceView}
      onClose={onClose}
      onImported={() => {
        void queryClient.invalidateQueries({ queryKey: ["invoices"] });
        void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
        void queryClient.invalidateQueries({ queryKey: ["payments"] });
      }}
    />
  );
}
