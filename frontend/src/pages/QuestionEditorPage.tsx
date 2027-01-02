/**
 * Question authoring: create and edit an existing question.
 *
 * Routes:
 *   /questions/new              create
 *   /questions/:questionId/edit edit an authorized question
 *
 * The form only exposes fields the backend actually stores. Source evidence is
 * associated through the selected topic (a question inherits its topic's
 * provenance); there is no invented per-question evidence field.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, FileQuestion, Save } from "lucide-react";
import { useAsyncData } from "@/hooks/useAsyncData";
import {
  Alert,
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

const QUESTION_TYPES = [
  "short_answer",
  "numeric",
  "code",
  "essay",
  "multiple_choice",
] as const;

interface FormState {
  topicId: string;
  conceptId: string;
  prompt: string;
  questionType: string;
  referenceAnswer: string;
}

const EMPTY_FORM: FormState = {
  topicId: "",
  conceptId: "",
  prompt: "",
  questionType: "short_answer",
  referenceAnswer: "",
};

function validate(
  form: FormState,
  checks: CheckDraft[],
): { fields: Record<string, string>; checkError: string | null } {
  const fields: Record<string, string> = {};
  if (!form.topicId) fields.topicId = "Choose the topic this question belongs to.";
  if (!form.prompt.trim()) fields.prompt = "Write the question prompt.";
  if (!QUESTION_TYPES.includes(form.questionType as (typeof QUESTION_TYPES)[number])) {
    fields.questionType = "Choose a supported question type.";
  }

  for (const [index, check] of checks.entries()) {
    if (check.kind === "none") continue;
    if (check.kind === "numeric" && !Number.isFinite(Number(check.expected))) {
      fields.checks = `Check ${index + 1}: enter a numeric expected value.`;
    }
    if (check.kind === "exact" && !check.expected.trim()) {
      fields.checks = `Check ${index + 1}: enter the expected answer.`;
    }
    if (
      (check.kind === "contains_all" || check.kind === "contains_any") &&
      !check.all.trim() &&
      !check.any.trim()
    ) {
      fields.checks = `Check ${index + 1}: enter at least one phrase.`;
    }
    if (check.kind === "regex" && !check.pattern.trim()) {
      fields.checks = `Check ${index + 1}: enter a regular expression.`;
    }
    if (check.kind === "prose_evidence" && !check.required_evidence.trim()) {
      fields.checks = `Check ${index + 1}: enter at least one evidence marker.`;
    }
  }

  let checkError: string | null = null;
  try {
    draftsToChecks(checks);
  } catch (error) {
    checkError = error instanceof Error ? error.message : "A custom check is invalid.";
  }
  return { fields, checkError };
}

export function QuestionEditorPage() {
  const { questionId } = useParams();
  const isEdit = Boolean(questionId);
  const navigate = useNavigate();
  const toast = useToast();

  const topics = useAsyncData((signal) => api.listTopics({ limit: 100 }, signal), []);
  const question = useAsyncData(
    (signal) => api.getQuestion(questionId!, signal),
    [questionId],
    { enabled: isEdit },
  );

  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [checks, setChecks] = useState<CheckDraft[]>([emptyCheck()]);
  const [initialized, setInitialized] = useState(!isEdit);
  const [dirty, setDirty] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  // Tagged with its topic so a previous topic's concepts are never offered.
  const concepts = useAsyncData(
    async (signal) => {
      const topicId = form.topicId;
      const graph = await api.getKnowledgeGraph({ topic_id: topicId, limit: 1000 }, signal);
      return { topicId, nodes: graph.nodes };
    },
    [form.topicId],
    { enabled: Boolean(form.topicId) },
  );

  useEffect(() => {
    if (!isEdit || !question.data || initialized) return;
    setForm({
      topicId: question.data.topic_id,
      conceptId: question.data.concept_id ?? "",
      prompt: question.data.prompt,
      questionType: question.data.question_type,
      referenceAnswer: question.data.reference_answer ?? "",
    });
    setChecks(checksToDrafts(question.data.checks));
    setInitialized(true);
    setDirty(false);
  }, [isEdit, question.data, initialized]);

  useEffect(() => {
    if (!dirty) return undefined;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  function change(patch: Partial<FormState>) {
    setForm((current) => ({ ...current, ...patch }));
    setDirty(true);
    setFieldErrors({});
  }

  function changeChecks(next: CheckDraft[]) {
    setChecks(next);
    setDirty(true);
    setFieldErrors({});
  }

  function cancel() {
    if (dirty && !window.confirm("Discard your unsaved changes?")) return;
    navigate(isEdit ? `/questions/${questionId}` : "/questions");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setFormError(null);

    const validation = validate(form, checks);
    if (Object.keys(validation.fields).length > 0 || validation.checkError) {
      setFieldErrors({
        ...validation.fields,
        ...(validation.checkError ? { checks: validation.checkError } : {}),
      });
      return;
    }

    let payloadChecks: Array<Record<string, unknown>>;
    try {
      payloadChecks = draftsToChecks(checks);
    } catch (error) {
      setFieldErrors({
        checks: error instanceof Error ? error.message : "A custom check is invalid.",
      });
      return;
    }

    const topic = topics.data?.items.find((item) => item.id === form.topicId);
    setSubmitting(true);
    try {
      const saved = isEdit
        ? await api.updateQuestion(questionId!, {
            org_id: topic?.org_id ?? undefined,
            expected_version: question.data!.version,
            topic_id: form.topicId,
            prompt: form.prompt.trim(),
            question_type: form.questionType,
            concept_id: form.conceptId || null,
            reference_answer: form.referenceAnswer.trim() || null,
            checks: payloadChecks,
          })
        : await api.createQuestion({
            org_id: topic?.org_id ?? undefined,
            topic_id: form.topicId,
            prompt: form.prompt.trim(),
            question_type: form.questionType,
            concept_id: form.conceptId || null,
            reference_answer: form.referenceAnswer.trim() || null,
            checks: payloadChecks,
          });
      setDirty(false);
      toast.success(
        isEdit ? "Question updated" : "Question created",
        `Saved as version ${saved.version}.`,
      );
      navigate(`/questions/${saved.id}`);
    } catch (error) {
      setFormError(toUserMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  const loading = topics.initialLoading || (isEdit && question.initialLoading);
  const loadError = topics.error ?? (isEdit ? question.error : null);

  if (loading) {
    return (
      <div className="card card--pad">
        <LoadingRow label={isEdit ? "Loading question…" : "Loading topics…"} />
      </div>
    );
  }

  if (loadError && (!topics.data || (isEdit && !question.data))) {
    return (
      <div className="card card--pad">
        <ErrorState
          error={loadError}
          onRetry={() => {
            topics.reload();
            if (isEdit) question.reload();
          }}
        />
      </div>
    );
  }

  if (isEdit && question.data && !question.data.reference_visible) {
    return (
      <div className="stack gap-4">
        <div className="page-head">
          <div className="page-head__title">
            <span className="page-head__eyebrow">Authoring</span>
            <h1>Edit question</h1>
          </div>
        </div>
        <Alert tone="danger" title="Authoring access required">
          The server withheld this question&apos;s grading material, so it cannot be
          edited from this account. Ask a faculty member or the topic owner for access.
        </Alert>
        <div>
          <Link to="/questions">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Back to catalogue
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  const loadedConcepts =
    concepts.data?.topicId === form.topicId ? concepts.data.nodes : null;
  const conceptOptions = (loadedConcepts ?? []).map(({ id, canonical_name }) => ({
    id,
    name: canonical_name,
  }));
  // Keep showing the saved concept while the list loads, or if it cannot load.
  if (form.conceptId && !conceptOptions.some((option) => option.id === form.conceptId)) {
    conceptOptions.unshift({
      id: form.conceptId,
      name: question.data?.concept_name ?? form.conceptId,
    });
  }
  let conceptHint = "Attempts update the learner's mastery of this concept.";
  if (!form.topicId) {
    conceptHint = "Choose a topic first.";
  } else if (concepts.error) {
    conceptHint = "This topic's concepts could not be loaded. Reload the page to choose one.";
  } else if (loadedConcepts?.length === 0) {
    conceptHint =
      "This topic has no concepts yet. Build its graph in Knowledge, then link this question.";
  } else if (!form.conceptId) {
    conceptHint = "Without a concept, attempts do not update mastery or schedule reviews.";
  }

  const availableTopics = topics.data?.items ?? [];
  if (availableTopics.length === 0) {
    return (
      <div className="stack gap-4">
        <div className="page-head">
          <div className="page-head__title">
            <span className="page-head__eyebrow">Authoring</span>
            <h1>New question</h1>
          </div>
        </div>
        <Alert tone="warning" title="No topics available">
          A question must belong to a topic you can author. Create a topic in Knowledge
          first, then return here.
        </Alert>
        <div>
          <Link to="/knowledge">
            <Button variant="secondary" icon={<ArrowLeft />}>
              Go to Knowledge
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="stack gap-5">
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Authoring</span>
          <h1>{isEdit ? "Edit question" : "New question"}</h1>
          <p className="page-head__desc">
            {isEdit
              ? "Saving increments the question version. Historical attempts keep the rubric version they were graded with."
              : "Create a question, attach it to a topic, and define deterministic grading checks."}
          </p>
        </div>
        <div className="page-head__actions">
          <Button variant="ghost" icon={<ArrowLeft />} onClick={cancel} disabled={submitting}>
            Cancel
          </Button>
        </div>
      </div>

      {formError && (
        <Alert tone="danger" title="Could not save this question">
          {formError}
        </Alert>
      )}

      <form className="stack gap-4" onSubmit={submit} noValidate>
        <Card title="Question" icon={<FileQuestion />}>
          <div className="stack gap-4">
            <div className="grid grid--2">
              <Field
                label="Topic"
                htmlFor="question-topic"
                error={fieldErrors.topicId}
                required
                hint="Questions inherit source evidence and visibility from their topic."
              >
                <select
                  id="question-topic"
                  className="input"
                  value={form.topicId}
                  disabled={submitting}
                  aria-invalid={fieldErrors.topicId ? "true" : undefined}
                  onChange={(event) => change({ topicId: event.target.value, conceptId: "" })}
                >
                  <option value="">Choose a topic…</option>
                  {availableTopics.map((topic) => (
                    <option key={topic.id} value={topic.id}>
                      {topic.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Question type" htmlFor="question-type" error={fieldErrors.questionType}>
                <select
                  id="question-type"
                  className="input"
                  value={form.questionType}
                  disabled={submitting}
                  onChange={(event) => change({ questionType: event.target.value })}
                >
                  {QUESTION_TYPES.map((type) => (
                    <option key={type} value={type}>
                      {type.replace("_", " ")}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <Field label="Concept" htmlFor="question-concept" hint={conceptHint}>
              <select
                id="question-concept"
                className="input"
                value={form.conceptId}
                disabled={submitting || !form.topicId}
                onChange={(event) => change({ conceptId: event.target.value })}
              >
                <option value="">Not linked</option>
                {conceptOptions.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.name}
                  </option>
                ))}
              </select>
            </Field>

            <Field
              label="Prompt"
              htmlFor="question-prompt"
              error={fieldErrors.prompt}
              required
              hint="Learners see this text. Do not put the answer in the prompt."
            >
              <textarea
                id="question-prompt"
                className="input"
                rows={5}
                value={form.prompt}
                disabled={submitting}
                aria-invalid={fieldErrors.prompt ? "true" : undefined}
                onChange={(event) => change({ prompt: event.target.value })}
              />
            </Field>

            <Field
              label="Reference answer"
              htmlFor="question-reference"
              hint="Visible only to topic authors. Learners never receive this field."
            >
              <textarea
                id="question-reference"
                className="input"
                rows={4}
                value={form.referenceAnswer}
                disabled={submitting}
                onChange={(event) => change({ referenceAnswer: event.target.value })}
              />
            </Field>
          </div>
        </Card>

        <Card title="Deterministic grading checks" icon={<FileQuestion />}>
          <div className="stack gap-3">
            <p className="text-sm text-muted">
              Checks are evaluated in order by the backend. A criterion with no check, an
              unknown check, or prose evidence is sent to human review instead of being
              guessed.
            </p>
            <CheckEditor checks={checks} onChange={changeChecks} disabled={submitting} />
            {fieldErrors.checks && (
              <Alert tone="danger" title="Check configuration">
                {fieldErrors.checks}
              </Alert>
            )}
          </div>
        </Card>

        <div className="row gap-3 wrap">
          <Button
            type="submit"
            variant="primary"
            icon={<Save />}
            disabled={submitting}
            aria-busy={submitting}
          >
            {submitting ? "Saving…" : isEdit ? "Save changes" : "Create question"}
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
