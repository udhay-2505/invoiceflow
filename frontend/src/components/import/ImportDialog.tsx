import axios from "axios";
import { CheckCircle2, FileSpreadsheet, Upload } from "lucide-react";
import { useState, type DragEvent, type ReactNode } from "react";
import { errorMessage } from "../../api/client";
import {
  confirmImport,
  downloadImportTemplate,
  previewImport,
  type Decision,
  type ImportCounts,
  type ImportKind,
  type ImportSummary,
} from "../../api/imports";
import type { ApiErrorBody } from "../../types/api";
import { Button } from "../ui/Button";
import { Modal } from "../ui/Modal";
import {
  allDecisions,
  decisionsToSend,
  planFor,
  plural,
  type Conflict,
  type StatusFilter,
} from "./importPlan";

const MAX_BYTES = 5 * 1024 * 1024;

export interface PreviewView<P> {
  counts: (preview: P) => ImportCounts;
  conflicts: (preview: P) => Conflict[];
  sampleRows: (preview: P) => number[];
  table: (args: {
    preview: P;
    decisions: Record<string, Decision>;
    onDecision: (key: string, decision: Decision) => void;
    filter: StatusFilter;
  }) => ReactNode;
}

type Step = "upload" | "preview" | "importing" | "done";

/**
 * The Excel import flow, shared by parties and invoices:
 * 1 download the template and upload the filled-in file; 2 preview (green new, yellow
 * duplicate, red error) and choose skip/update per duplicate; 3 import, then a summary.
 */
export function ImportDialog<P>({
  kind,
  title,
  unit,
  intro,
  view,
  onClose,
  onImported,
}: {
  kind: ImportKind;
  title: string;
  /** e.g. ['party', 'parties'] */
  unit: [string, string];
  intro: ReactNode;
  view: PreviewView<P>;
  onClose: () => void;
  onImported: () => void;
}) {
  const [step, setStep] = useState<Step>("upload");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<P | null>(null);
  const [decisions, setDecisions] = useState<Record<string, Decision>>({});
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [checking, setChecking] = useState(false);
  const [templateBusy, setTemplateBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [summary, setSummary] = useState<ImportSummary | null>(null);
  const [dragging, setDragging] = useState(false);

  const fileProblem = (error: unknown) => {
    const fields = axios.isAxiosError<ApiErrorBody>(error)
      ? error.response?.data?.error?.fields
      : undefined;
    return (
      fields?.file?.join(" ") ??
      fields?.decisions?.join(" ") ??
      errorMessage(error)
    );
  };

  const check = async (chosen: File | undefined) => {
    if (!chosen || checking) return;
    setProblem(null);
    if (!/\.xlsx$/i.test(chosen.name))
      return setProblem("Choose an Excel .xlsx file (use the template).");
    if (chosen.size > MAX_BYTES)
      return setProblem("The file is larger than 5 MB.");
    setFile(chosen);
    setChecking(true);
    try {
      const result = await previewImport<P>(kind, chosen);
      setPreview(result);
      setDecisions({});
      setFilter("all");
      setStep("preview");
    } catch (error) {
      setProblem(fileProblem(error));
    } finally {
      setChecking(false);
    }
  };

  const getTemplate = async () => {
    setTemplateBusy(true);
    setProblem(null);
    try {
      await downloadImportTemplate(kind);
    } catch (error) {
      setProblem(errorMessage(error));
    } finally {
      setTemplateBusy(false);
    }
  };

  const conflicts = preview ? view.conflicts(preview) : [];
  const counts = preview
    ? view.counts(preview)
    : { new: 0, duplicate: 0, error: 0 };
  const plan = planFor(counts, conflicts, decisions);
  const toImport = plan.create + plan.update;
  const updatable = conflicts.filter((c) => c.canUpdate);

  const runImport = async () => {
    if (!file) return;
    setProblem(null);
    setStep("importing");
    try {
      const result = await confirmImport(
        kind,
        file,
        decisionsToSend(conflicts, decisions),
      );
      setSummary(result);
      setStep("done");
      onImported();
    } catch (error) {
      setProblem(fileProblem(error));
      setStep("preview");
    }
  };

  const onDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setDragging(false);
    void check(event.dataTransfer.files[0]);
  };

  return (
    <Modal
      title={title}
      onClose={onClose}
      closeDisabled={step === "importing"}
      wide
      className={step === "preview" ? "import-modal-preview" : undefined}
    >
      <ol className="import-steps" aria-label="Steps">
        {(["Upload", "Review", "Import"] as const).map((label, index) => {
          const current = step === "upload" ? 0 : step === "preview" ? 1 : 2;
          return (
            <li
              key={label}
              aria-current={index === current ? "step" : undefined}
              data-done={index < current || undefined}
            >
              <span className="import-step-number">{index + 1}</span> {label}
            </li>
          );
        })}
      </ol>

      {problem && (
        <p className="form-error" role="alert">
          {problem}
        </p>
      )}

      {step === "upload" && (
        <div className="import-upload">
          <div className="import-intro">{intro}</div>
          <div className="import-template">
            <div>
              <strong>Download the template</strong>
              <p className="muted small">
                Fill in one row per {unit[0]} (the first row is an example to
                replace).
              </p>
            </div>
            <Button
              icon={<FileSpreadsheet size={14} aria-hidden="true" />}
              onClick={getTemplate}
              loading={templateBusy}
            >
              {kind}_template.xlsx
            </Button>
          </div>
          <label
            className={`dropzone import-dropzone${dragging ? " dropzone-active" : ""}${checking ? " dropzone-busy" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <Upload size={20} aria-hidden="true" />
            <strong>
              {checking
                ? `Checking ${file?.name ?? "the file"}…`
                : "Drop your filled-in .xlsx here, or click to choose"}
            </strong>
            <span className="muted small">
              Up to 1000 rows · 5 MB · nothing is saved until you confirm
            </span>
            <input
              type="file"
              accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="visually-hidden"
              disabled={checking}
              onChange={(e) => {
                void check(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </div>
      )}

      {step === "preview" && preview && (
        <div className="import-preview">
          <div className="import-counts" role="group" aria-label="Show">
            {(
              [
                [
                  "all",
                  `All (${counts.new + counts.duplicate + counts.error})`,
                ],
                ["new", `${counts.new} new`],
                [
                  "duplicate",
                  `${plural(counts.duplicate, "duplicate", "duplicates")}`,
                ],
                ["error", `${counts.error} with errors`],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                className={`import-chip import-chip-${value}`}
                aria-pressed={filter === value}
                onClick={() => setFilter(value)}
              >
                {label}
              </button>
            ))}
            {updatable.length > 0 && (
              <span className="import-bulk">
                Duplicates:
                <button
                  type="button"
                  className="btn-link small"
                  onClick={() => setDecisions(allDecisions(conflicts, "skip"))}
                >
                  Skip all
                </button>
                <button
                  type="button"
                  className="btn-link small"
                  onClick={() =>
                    setDecisions(allDecisions(conflicts, "update"))
                  }
                >
                  Update all
                </button>
              </span>
            )}
          </div>
          {view.sampleRows(preview).length > 0 && (
            <p className="muted small">
              Row {view.sampleRows(preview).join(", ")} is the template's
              example and is ignored.
            </p>
          )}
          <div className="import-table-wrap">
            {view.table({
              preview,
              decisions,
              onDecision: (key, decision) =>
                setDecisions((current) => ({ ...current, [key]: decision })),
              filter,
            })}
          </div>
          <p className="import-plan" aria-live="polite">
            Will create <strong>{plan.create}</strong>, update{" "}
            <strong>{plan.update}</strong> and skip <strong>{plan.skip}</strong>{" "}
            {unit[1]}
            {plan.errors > 0 && (
              <>
                .{" "}
                <span className="import-plan-errors">
                  {plural(plan.errors, unit[0], unit[1])} with errors won't be
                  imported
                </span>{" "}
                (fix the file and upload it again to include them)
              </>
            )}
            .
          </p>
          <div className="form-actions">
            <Button
              onClick={() => {
                setStep("upload");
                setPreview(null);
                setProblem(null);
              }}
            >
              Choose another file
            </Button>
            <Button
              variant="primary"
              onClick={runImport}
              disabled={toImport === 0}
            >
              {toImport === 0
                ? "Nothing to import"
                : `Import ${plural(toImport, unit[0], unit[1])}`}
            </Button>
          </div>
        </div>
      )}

      {step === "importing" && (
        <div className="import-progress" role="status">
          <div className="import-progress-bar" aria-hidden="true">
            <span />
          </div>
          <p>
            Importing {plural(toImport, unit[0], unit[1])}… keep this window
            open.
          </p>
        </div>
      )}

      {step === "done" && summary && (
        <div className="import-done" role="status">
          <CheckCircle2
            size={32}
            aria-hidden="true"
            className="import-done-icon"
          />
          <p className="import-done-title">Import complete</p>
          <ul className="import-summary">
            <li>
              <strong>{summary.created}</strong> created
            </li>
            <li>
              <strong>{summary.updated}</strong> updated
            </li>
            <li>
              <strong>{summary.skipped}</strong> skipped
            </li>
            {summary.errors > 0 && (
              <li className="import-summary-errors">
                <strong>{summary.errors}</strong> not imported (errors)
              </li>
            )}
          </ul>
          <div className="form-actions">
            <Button variant="primary" onClick={onClose}>
              Done
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
