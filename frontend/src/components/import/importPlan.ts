import type { Decision, ImportCounts, RowStatus } from "../../api/imports";

/** One duplicate the user decides on: its key (row number or invoice number). */
export interface Conflict {
  key: string;
  /** False when the server says it can only be skipped (e.g. archived, payments). */
  canUpdate: boolean;
}

export type StatusFilter = "all" | RowStatus;

export interface Plan {
  create: number;
  update: number;
  skip: number;
  errors: number;
}

/** What the import will do with these choices (duplicates default to skip). */
export function planFor(
  counts: ImportCounts,
  conflicts: Conflict[],
  decisions: Record<string, Decision>,
): Plan {
  const update = conflicts.filter(
    (c) => c.canUpdate && decisions[c.key] === "update",
  ).length;
  return {
    create: counts.new,
    update,
    skip: counts.duplicate - update,
    errors: counts.error,
  };
}

/** Only the "update" choices are sent; everything else is skipped by the server. */
export function decisionsToSend(
  conflicts: Conflict[],
  decisions: Record<string, Decision>,
): Record<string, Decision> {
  return Object.fromEntries(
    conflicts
      .filter((c) => c.canUpdate && decisions[c.key] === "update")
      .map((c) => [c.key, "update" as const]),
  );
}

export function allDecisions(
  conflicts: Conflict[],
  decision: Decision,
): Record<string, Decision> {
  return Object.fromEntries(
    conflicts.filter((c) => c.canUpdate).map((c) => [c.key, decision]),
  );
}

export const STATUS_LABEL: Record<RowStatus, string> = {
  new: "New",
  duplicate: "Duplicate",
  error: "Error",
};
export const STATUS_TONE = {
  new: "success",
  duplicate: "warning",
  error: "danger",
} as const;

export function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}
