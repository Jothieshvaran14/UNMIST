/**
 * Rubric authoring: create a rubric, or edit the latest version.
 *
 * Routes:
 *   /questions/:questionId/rubrics/new             create version 1
 *   /questions/:questionId/rubrics/:rubricId/edit  create a new version
 *
 * Rubrics are immutable. Saving an edit does not mutate the rubric the caller
 * opened; the backend writes a new version row. Historical attempts keep the
 * rubric version they were graded with, which this page states explicitly.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  ListChecks,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { useAsyncData } from "@/hooks/useAsyncData";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorState,
  Field,
  LoadingRow,
  toUserMessage,
  useToast,
} from "@/components/ui";
import {
  CheckEditor,
  checksToDrafts,
  draftsToChecks,
  emptyCheck,
  type CheckDraft,
} from "@/components/CheckEditor";
import * as api from "@/services/api";
import type { RubricCriterion } from "@/types/api";

interface CriterionDraft {
  key: string;
  id: string;
  description: string;
  maxPoints: string;
  partialCredit: boolean;
  alternatives: string;
  checks: CheckDraft[];
}

interface CriterionErrors {
  id?: string;
  description?: string;
  maxPoints?: string;
  checks?: string;
}

const MAX_CRITERIA = 50;

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function newCriterion(key: string): CriterionDraft {
  return {
    key,
    id: "",
    description: "",
    maxPoints: "1",
    partialCredit: false,
    alternatives: "",
    checks: [emptyCheck()],
  };
}

function criteriaToDrafts(
  criteria: RubricCriterion[],
  nextKey: () => string,
): CriterionDraft[] {
  if (criteria.length === 0) return [newCriterion(nextKey())];
  return criteria.map((criterion) => ({
    key: nextKey(),
    id: criterion.id,
    description: criterion.description,
    maxPoints: String(criterion.max_points),
    partialCredit: criterion.partial_credit,
    alternatives: criterion.acceptable_alternatives.join(", "),
    checks:
      criterion.check && Object.keys(criterion.check).length > 0
        ? checksToDrafts([criterion.check])
        : [emptyCheck()],
  }));
}

function validate(drafts: CriterionDraft[]): {
  general: string | null;
  errors: Record<string, CriterionErrors>;
} {
  const errors: Record<string, CriterionErrors> = {};
  if (drafts.length === 0) {
    return { general: "Add at least one criterion before saving.", errors };
  }
  if (drafts.length > MAX_CRITERIA) {
    return {
      general: `A rubric can contain at most ${MAX_CRITERIA} criteria.`,
      errors,
    };
  }

  const seen = new Map<string, string>();
  for (const draft of drafts) {
    const entry: CriterionErrors = {};
    const id = draft.id.trim();
    if (!id) {
      entry.id = "Give this criterion a stable id.";
    } else if (seen.has(id)) {
      entry.id = "Criterion ids must be unique within a rubric.";
    } else {
      seen.set(id, draft.key);
    }
    if (!draft.description.trim()) {
      entry.description = "Describe what this criterion checks.";
    }
    const points = Number(draft.maxPoints);
    if (!Number.isFinite(points) || points <= 0) {
      entry.maxPoints = "Points must be a positive number.";
    }
    try {
      const checks = draftsToChecks(draft.checks);
      if (draft.checks.some((check) => check.kind === "numeric")) {
        const numeric = draft.checks.find((check) => check.kind === "numeric");
        if (numeric && !Number.isFinite(Number(numeric.expected))) {
          entry.checks = "Enter a numeric expected value for the numeric check.";
        }
      }
      if (draft.checks.some((check) => check.kind === "regex" && !check.pattern.trim())) {
        entry.checks = "Enter a regular expression for the regex check.";
      }
      if (
        draft.checks.some(
          (check) =>
            (check.kind === "contains_all" || check.kind === "contains_any") &&
            splitList(check.all).length === 0 &&
            splitList(check.any).length === 0,
        )
      ) {
        entry.checks = "Enter at least one phrase for the contains check.";
      }
      if (
        draft.checks.some(
          (check) => check.kind === "prose_evidence" && !check.required_evidence.trim(),
        )
      ) {
        entry.checks = "Enter at least one evidence marker for the prose check.";
      }
      if (checks.length > 1) {
        entry.checks = "A criterion carries exactly one check.";
      }
    } catch (error) {
      entry.checks =
        error instanceof Error ? error.message : "A custom check is invalid.";
    }
    if (Object.keys(entry).length > 0) errors[draft.key] = entry;
  }

  return {
    general:
      Object.keys(errors).length > 0
        ? "Fix the highlighted criteria before saving."
        : null,
    errors,
  };
}

export function RubricEditorPage() {
  const { questionId = "", rubricId } = useParams();
  const isEdit = Boolean(rubricId);
  const navigate = useNavigate();
  const toast = useToast();

  const keyCounter = useRef(0);
  const nextKey = () => {
    keyCounter.current += 1;
    return `criterion-${keyCounter.current}`;
  };

  const question = useAsyncData((signal) => api.getQuestion(questionId, signal), [questionId]);
  const rubric = useAsyncData(
    (signal) => api.getRubric(rubricId!, signal),
    [rubricId],
    { enabled: isEdit },
  );

  const [drafts, setDrafts] = useState<CriterionDraft[]>(() => [newCriterion("criterion-0")]);
  const [initialized, setInitialized] = useState(!isEdit);
  const [dirty, setDirty] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [generalError, setGeneralError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, CriterionErrors>>({});
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!isEdit || !rubric.data || initialized) return;
    setDrafts(criteriaToDrafts(rubric.data.criteria, nextKey));
    setInitialized(true);
    setDirty(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEdit, rubric.data, initialized]);

  useEffect(() => {
    if (!dirty) return undefined;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  function updateDraft(key: string, patch: Partial<CriterionDraft>) {
    setDrafts((current) =>
      current.map((draft) => (draft.key === key ? { ...draft, ...patch } : draft)),
    );
    setDirty(true);
    setFieldErrors((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
    setGeneralError(null);
  }

  function addCriterion() {
    if (drafts.length >= MAX_CRITERIA) return;
    setDrafts((current) => [...current, newCriterion(nextKey())]);
    setDirty(true);
  }

  function removeCriterion(key: string) {
    setDrafts((current) => current.filter((draft) => draft.key !== key));
    setDirty(true);
  }

  function moveCriterion(key: string, direction: -1 | 1) {
    setDrafts((current) => {
      const index = current.findIndex((draft) => draft.key === key);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= current.length) return current;
      const next = [...current];
      const [moved] = next.splice(index, 1);
      next.splice(target, 0, moved);
      return next;
    });
    setDirty(true);
  }

  function cancel() {
    if (dirty && !window.confirm("Discard your unsaved rubric changes?")) return;
    navigate(`/questions/${questionId}`);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setFormError(null);

    const validation = validate(drafts);
    if (validation.general || Object.keys(validation.errors).length > 0) {
      setGeneralError(validation.general);
      setFieldErrors(validation.errors);
      return;
    }

    const criteria = drafts.map((draft) => ({
      id: draft.id.trim(),
      description: draft.description.trim(),
      max_points: Number(draft.maxPoints),
      check: draftsToChecks(draft.checks)[0] ?? {},
      partial_credit: draft.partialCredit,
      acceptable_alternatives: splitList(draft.alternatives),
    }));

    setSubmitting(true);
    try {
      const saved = isEdit
        ? await api.updateRubric(questionId, rubricId!, {
            expected_version: rubric.data!.version,
            criteria,
          })
        : await api.createRubric(questionId, { criteria });
      setDirty(false);
      toast.success(
        isEdit ? "Rubric version created" : "Rubric created",
        `Version ${saved.version} is now the current rubric.`,
      );
      navigate(`/questions/${questionId}`);
    } catch (error) {
      setFormError(toUserMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  const loading = question.initialLoading || (isEdit && rubric.initialLoading);
  const loadError = question.error ?? (isEdit ? rubric.error : null);

  if (loading) {
    return (
      <div className="card card--pad">
        <LoadingRow label="Loading rubric editor…" />
      </div>
    );
  }

  if (loadError && (!question.data || (isEdit && !rubric.data))) {
    return (
      <div className="card card--pad">
        <ErrorState
          error={loadError}
          onRetry={() => {
            question.reload();
            if (isEdit) rubric.reload();
          }}
        />
      </div>
    );
  }

  if (!question.data) {
    return (
      <div className="card card--pad">
        <ErrorState error="Question not found." />
      </div>
    );
  }

  if (!question.data.reference_visible) {
    return (
      <div className="stack gap-4">
        <div className="page-head">
          <div className="page-head__title">
            <span className="page-head__eyebrow">Authoring</span>
            <h1>Rubric editor</h1>
          </div>
        </div>
        <Alert tone="danger" title="Authoring access required">
          The server withheld this question&apos;s grading material, so its rubric cannot be
          authored from this account.
        </Alert>
        <div>
          <Link to={`/questions/${questionId}`}>
            <Button variant="ghost" icon={<ArrowLeft />}>
              Back to question
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  if (isEdit && rubric.data && rubric.data.question_id !== questionId) {
    return (
      <div className="card card--pad">
        <ErrorState error="That rubric does not belong to this question." />
      </div>
    );
  }

  const totalPoints = drafts.reduce((sum, draft) => {
    const value = Number(draft.maxPoints);
    return sum + (Number.isFinite(value) ? value : 0);
  }, 0);

  return (
    <div className="stack gap-5">
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Authoring · rubric</span>
          <h1>{isEdit ? `Edit rubric v${rubric.data?.version ?? ""}` : "New rubric"}</h1>
          <p className="page-head__desc">
            {isEdit
              ? "Saving creates a new immutable version. Historical attempts keep the version they were graded with."
              : "Define ordered criteria. Each criterion is graded by one deterministic check; a criterion without a check is sent to human review."}
          </p>
        </div>
        <div className="page-head__actions">
          <Link to={`/questions/${questionId}`}>
            <Button variant="ghost" icon={<ArrowLeft />}>
              Question
            </Button>
          </Link>
          <Button variant="ghost" onClick={cancel} disabled={submitting}>
            Cancel
          </Button>
        </div>
      </div>

      <Alert tone="info" title="Grading context">
        <p style={{ margin: 0 }}>
          Question: <strong>{question.data.prompt}</strong>
        </p>
        <p style={{ margin: "var(--space-2) 0 0" }}>
          Total available points: <strong>{totalPoints}</strong>. Points are used for scoring;
          weights are not a separate field in the API.
        </p>
      </Alert>

      {formError && (
        <Alert tone="danger" title="Could not save this rubric">
          {formError}
        </Alert>
      )}

      {generalError && (
        <Alert tone="warning" title="Rubric needs attention">
          {generalError}
        </Alert>
      )}

      <form className="stack gap-4" onSubmit={submit} noValidate>
        {drafts.map((draft, index) => {
          const errors = fieldErrors[draft.key] ?? {};
          return (
            <Card
              key={draft.key}
              title={`Criterion ${index + 1}`}
              icon={<ListChecks />}
              action={
                <div className="row gap-1">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="btn--icon"
                    aria-label={`Move criterion ${index + 1} up`}
                    disabled={submitting || index === 0}
                    onClick={() => moveCriterion(draft.key, -1)}
                  >
                    <ArrowUp />
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="btn--icon"
                    aria-label={`Move criterion ${index + 1} down`}
                    disabled={submitting || index === drafts.length - 1}
                    onClick={() => moveCriterion(draft.key, 1)}
                  >
                    <ArrowDown />
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    className="btn--icon"
                    aria-label={`Remove criterion ${index + 1}`}
                    disabled={submitting || drafts.length === 1}
                    onClick={() => removeCriterion(draft.key)}
                  >
                    <Trash2 />
                  </Button>
                </div>
              }
            >
              <div className="stack gap-4">
                <div className="grid grid--2">
                  <Field
                    label="Criterion id"
                    htmlFor={`criterion-id-${draft.key}`}
                    error={errors.id}
                    required
                    hint="Stable id stored with every result. Changing it starts a new criterion identity."
                  >
                    <input
                      id={`criterion-id-${draft.key}`}
                      className="input mono"
                      value={draft.id}
                      disabled={submitting}
                      aria-invalid={errors.id ? "true" : undefined}
                      onChange={(event) => updateDraft(draft.key, { id: event.target.value })}
                    />
                  </Field>
                  <Field
                    label="Maximum points"
                    htmlFor={`criterion-points-${draft.key}`}
                    error={errors.maxPoints}
                    required
                  >
                    <input
                      id={`criterion-points-${draft.key}`}
                      className="input"
                      inputMode="decimal"
                      value={draft.maxPoints}
                      disabled={submitting}
                      aria-invalid={errors.maxPoints ? "true" : undefined}
                      onChange={(event) =>
                        updateDraft(draft.key, { maxPoints: event.target.value })
                      }
                    />
                  </Field>
                </div>

                <Field
                  label="Description"
                  htmlFor={`criterion-description-${draft.key}`}
                  error={errors.description}
                  required
                >
                  <textarea
                    id={`criterion-description-${draft.key}`}
                    className="input"
                    rows={3}
                    value={draft.description}
                    disabled={submitting}
                    aria-invalid={errors.description ? "true" : undefined}
                    onChange={(event) =>
                      updateDraft(draft.key, { description: event.target.value })
                    }
                  />
                </Field>

                <Field
                  label="Acceptable alternatives"
                  htmlFor={`criterion-alternatives-${draft.key}`}
                  hint="Comma-separated. Used by exact/numeric checks as alternate accepted answers."
                >
                  <input
                    id={`criterion-alternatives-${draft.key}`}
                    className="input"
                    value={draft.alternatives}
                    disabled={submitting}
                    onChange={(event) =>
                      updateDraft(draft.key, { alternatives: event.target.value })
                    }
                  />
                </Field>

                <label className="row gap-2 text-sm" htmlFor={`criterion-partial-${draft.key}`}>
                  <input
                    id={`criterion-partial-${draft.key}`}
                    type="checkbox"
                    checked={draft.partialCredit}
                    disabled={submitting}
                    onChange={(event) =>
                      updateDraft(draft.key, { partialCredit: event.target.checked })
                    }
                  />
                  Allow partial credit when the check has evidence but does not fully pass
                </label>

                <div className="stack gap-2">
                  <div className="row gap-2 wrap">
                    <strong>Check</strong>
                    <Badge tone="neutral">one per criterion</Badge>
                  </div>
                  <CheckEditor
                    checks={draft.checks}
                    onChange={(checks) => updateDraft(draft.key, { checks })}
                    disabled={submitting}
                    label="Criterion check"
                    single
                  />
                  {errors.checks && (
                    <Alert tone="danger" title="Check configuration">
                      {errors.checks}
                    </Alert>
                  )}
                </div>
              </div>
            </Card>
          );
        })}

        <div className="row gap-3 wrap">
          <Button
            type="button"
            variant="secondary"
            icon={<Plus />}
            onClick={addCriterion}
            disabled={submitting || drafts.length >= MAX_CRITERIA}
          >
            Add criterion
          </Button>
          <Button
            type="submit"
            variant="primary"
            icon={<Save />}
            disabled={submitting}
            aria-busy={submitting}
          >
            {submitting ? "Saving…" : isEdit ? "Save as new version" : "Create rubric"}
          </Button>
          <Button type="button" variant="ghost" onClick={cancel} disabled={submitting}>
            Cancel
          </Button>
          {dirty && <span className="text-sm text-muted">Unsaved changes</span>}
        </div>
      </form>
    </div>
  );
}
