/**
 * Structured editor for deterministic grading checks.
 *
 * The backend accepts an open JSON object per check, but authors should not
 * have to hand-write JSON. This component exposes every supported check kind
 * with the fields that kind actually uses, and keeps a JSON escape hatch for
 * any check kind a future backend adds.
 */

import { Plus, Trash2 } from "lucide-react";
import { Button, Field } from "@/components/ui";

export const CHECK_KINDS = [
  "none",
  "numeric",
  "exact",
  "contains_all",
  "contains_any",
  "regex",
  "code",
  "prose_evidence",
  "custom",
] as const;

export type CheckKind = (typeof CHECK_KINDS)[number];

export interface CheckDraft {
  kind: CheckKind;
  expected: string;
  tolerance: string;
  all: string;
  any: string;
  pattern: string;
  code: string;
  expected_stdout: string;
  required_evidence: string;
  raw: string;
}

const SUPPORTED = new Set<string>(CHECK_KINDS);

export function emptyCheck(): CheckDraft {
  return {
    kind: "none",
    expected: "",
    tolerance: "",
    all: "",
    any: "",
    pattern: "",
    code: "",
    expected_stdout: "",
    required_evidence: "",
    raw: "{}",
  };
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function checksToDrafts(
  checks: Array<Record<string, unknown>> | undefined,
): CheckDraft[] {
  return (checks ?? []).map((check) => {
    const kind = typeof check.kind === "string" ? check.kind : "";
    const draft = emptyCheck();
    if (!SUPPORTED.has(kind) || kind === "custom") {
      return { ...draft, kind: "custom", raw: JSON.stringify(check, null, 2) };
    }
    draft.kind = kind as CheckKind;
    draft.expected = check.expected === undefined ? "" : String(check.expected);
    draft.tolerance = check.tolerance === undefined ? "" : String(check.tolerance);
    draft.all = Array.isArray(check.all) ? check.all.join(", ") : "";
    draft.any = Array.isArray(check.any) ? check.any.join(", ") : "";
    draft.pattern = typeof check.pattern === "string" ? check.pattern : "";
    draft.code = typeof check.code === "string" ? check.code : "";
    draft.expected_stdout =
      check.expected_stdout === undefined ? "" : String(check.expected_stdout);
    draft.required_evidence = Array.isArray(check.required_evidence)
      ? check.required_evidence.join(", ")
      : "";
    return draft;
  });
}

/** Convert drafts to the backend contract. Throws on invalid custom JSON. */
export function draftsToChecks(drafts: CheckDraft[]): Array<Record<string, unknown>> {
  return drafts
    .filter((draft) => draft.kind !== "none")
    .map((draft) => {
      if (draft.kind === "custom") {
        const parsed = JSON.parse(draft.raw || "{}") as unknown;
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("A custom check must be a JSON object.");
        }
        return parsed as Record<string, unknown>;
      }
      const check: Record<string, unknown> = { kind: draft.kind };
      if (draft.kind === "numeric") {
        check.expected = Number(draft.expected);
        if (draft.tolerance.trim()) check.tolerance = Number(draft.tolerance);
      } else if (draft.kind === "exact") {
        check.expected = draft.expected;
      } else if (draft.kind === "contains_all") {
        check.all = splitList(draft.all);
      } else if (draft.kind === "contains_any") {
        check.any = splitList(draft.any);
      } else if (draft.kind === "regex") {
        check.pattern = draft.pattern;
      } else if (draft.kind === "code") {
        check.code = draft.code;
        if (draft.expected_stdout.trim()) {
          check.expected_stdout = draft.expected_stdout;
        }
      } else if (draft.kind === "prose_evidence") {
        check.required_evidence = splitList(draft.required_evidence);
      }
      return check;
    });
}

function update(
  drafts: CheckDraft[],
  index: number,
  patch: Partial<CheckDraft>,
): CheckDraft[] {
  return drafts.map((draft, current) =>
    current === index ? { ...draft, ...patch } : draft,
  );
}

export function CheckEditor({
  checks,
  onChange,
  disabled = false,
  label = "Grading check",
  single = false,
}: {
  checks: CheckDraft[];
  onChange: (next: CheckDraft[]) => void;
  disabled?: boolean;
  label?: string;
  /** A rubric criterion carries exactly one check; hide the add control then. */
  single?: boolean;
}) {
  return (
    <div className="stack gap-3">
      {checks.length === 0 && (
        <p className="text-sm text-muted">
          No deterministic check. A criterion with no check is flagged for human review
          instead of being guessed.
        </p>
      )}
      {checks.map((draft, index) => (
        <div
          key={index}
          className="card card--flat card--pad"
          style={{ border: "1px solid var(--border)" }}
        >
          <div className="row gap-3 wrap" style={{ alignItems: "flex-end" }}>
            <Field label={`${label} ${index + 1} kind`} htmlFor={`check-kind-${index}`}>
              <select
                id={`check-kind-${index}`}
                className="input"
                value={draft.kind}
                disabled={disabled}
                onChange={(event) =>
                  onChange(
                    update(checks, index, {
                      kind: event.target.value as CheckKind,
                    }),
                  )
                }
              >
                {CHECK_KINDS.map((kind) => (
                  <option key={kind} value={kind}>
                    {kind === "none" ? "none (human review)" : kind}
                  </option>
                ))}
              </select>
            </Field>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              icon={<Trash2 />}
              disabled={disabled}
              onClick={() => onChange(checks.filter((_, current) => current !== index))}
              aria-label={`Remove ${label.toLowerCase()} ${index + 1}`}
            >
              Remove
            </Button>
          </div>

          {draft.kind === "numeric" && (
            <div className="grid grid--2">
              <Field label="Expected value" htmlFor={`check-expected-${index}`} required>
                <input
                  id={`check-expected-${index}`}
                  className="input"
                  inputMode="decimal"
                  value={draft.expected}
                  disabled={disabled}
                  onChange={(event) =>
                    onChange(update(checks, index, { expected: event.target.value }))
                  }
                />
              </Field>
              <Field
                label="Tolerance"
                htmlFor={`check-tolerance-${index}`}
                hint="Optional. Defaults to an exact floating-point comparison."
              >
                <input
                  id={`check-tolerance-${index}`}
                  className="input"
                  inputMode="decimal"
                  value={draft.tolerance}
                  disabled={disabled}
                  onChange={(event) =>
                    onChange(update(checks, index, { tolerance: event.target.value }))
                  }
                />
              </Field>
            </div>
          )}

          {draft.kind === "exact" && (
            <Field label="Expected answer" htmlFor={`check-expected-${index}`} required>
              <input
                id={`check-expected-${index}`}
                className="input"
                value={draft.expected}
                disabled={disabled}
                onChange={(event) =>
                  onChange(update(checks, index, { expected: event.target.value }))
                }
              />
            </Field>
          )}

          {(draft.kind === "contains_all" || draft.kind === "contains_any") && (
            <Field
              label={draft.kind === "contains_all" ? "Required phrases" : "Accepted phrases"}
              htmlFor={`check-list-${index}`}
              hint="Comma-separated."
              required
            >
              <input
                id={`check-list-${index}`}
                className="input"
                value={draft.kind === "contains_all" ? draft.all : draft.any}
                disabled={disabled}
                onChange={(event) =>
                  onChange(
                    update(
                      checks,
                      index,
                      draft.kind === "contains_all"
                        ? { all: event.target.value }
                        : { any: event.target.value },
                    ),
                  )
                }
              />
            </Field>
          )}

          {draft.kind === "regex" && (
            <Field label="Regular expression" htmlFor={`check-pattern-${index}`} required>
              <input
                id={`check-pattern-${index}`}
                className="input mono"
                value={draft.pattern}
                disabled={disabled}
                onChange={(event) =>
                  onChange(update(checks, index, { pattern: event.target.value }))
                }
              />
            </Field>
          )}

          {draft.kind === "code" && (
            <div className="stack gap-3">
              <Field
                label="Code to execute"
                htmlFor={`check-code-${index}`}
                hint="Servers do not run code by default. The criterion then goes to human review."
              >
                <textarea
                  id={`check-code-${index}`}
                  className="input mono"
                  rows={5}
                  value={draft.code}
                  disabled={disabled}
                  onChange={(event) =>
                    onChange(update(checks, index, { code: event.target.value }))
                  }
                />
              </Field>
              <Field
                label="Expected stdout"
                htmlFor={`check-stdout-${index}`}
                hint="Optional. When set, stdout must match after whitespace normalisation."
              >
                <input
                  id={`check-stdout-${index}`}
                  className="input mono"
                  value={draft.expected_stdout}
                  disabled={disabled}
                  onChange={(event) =>
                    onChange(update(checks, index, { expected_stdout: event.target.value }))
                  }
                />
              </Field>
            </div>
          )}

          {draft.kind === "prose_evidence" && (
            <Field
              label="Required evidence markers"
              htmlFor={`check-evidence-${index}`}
              hint="Comma-separated. The criterion is always sent to human review."
              required
            >
              <input
                id={`check-evidence-${index}`}
                className="input"
                value={draft.required_evidence}
                disabled={disabled}
                onChange={(event) =>
                  onChange(update(checks, index, { required_evidence: event.target.value }))
                }
              />
            </Field>
          )}

          {draft.kind === "custom" && (
            <Field
              label="Custom check JSON"
              htmlFor={`check-raw-${index}`}
              hint="Used only for a check kind this UI does not know yet."
            >
              <textarea
                id={`check-raw-${index}`}
                className="input mono"
                rows={5}
                value={draft.raw}
                disabled={disabled}
                onChange={(event) =>
                  onChange(update(checks, index, { raw: event.target.value }))
                }
              />
            </Field>
          )}
        </div>
      ))}
      {(!single || checks.length === 0) && (
        <div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            icon={<Plus />}
            disabled={disabled}
            onClick={() => onChange([...checks, emptyCheck()])}
          >
            Add check
          </Button>
        </div>
      )}
    </div>
  );
}
