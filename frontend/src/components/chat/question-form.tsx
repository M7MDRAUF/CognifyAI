"use client";

import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { LlmConfig } from "@/lib/types/llm";
import type {
  AnswerModel,
  QueryCreateInput,
  ResponseStyle,
  RetrievalMode,
} from "@/lib/types/query";

const RETRIEVAL_MODES: RetrievalMode[] = ["hybrid", "semantic", "lexical"];
const RESPONSE_STYLES: ResponseStyle[] = ["detailed", "concise"];
const ANSWER_MODELS: AnswerModel[] = ["powerful", "fast"];

const UNCONFIGURED_WARNING =
  "No external LLM API is configured, so every answer uses the built-in offline provider. " +
  "Set LLM_PROVIDER=openai and LLM_API_KEY to choose a model.";

const RETRIEVAL_DESCRIPTIONS: Record<RetrievalMode, string> = {
  hybrid: "Combines vector similarity and keyword search (recommended)",
  semantic: "Vector similarity only — best for conceptual questions",
  lexical: "Keyword search only — best for exact terms",
};

const STYLE_DESCRIPTIONS: Record<ResponseStyle, string> = {
  detailed: "Full analysis with supporting evidence",
  concise: "Brief recommendation with key points only",
};

interface QuestionFormProps {
  disabled: boolean;
  onSubmit: (input: QueryCreateInput) => void;
  /** Undefined while the capability request is in flight or has failed. */
  llmConfig?: LlmConfig;
}

export function QuestionForm({ disabled, onSubmit, llmConfig }: QuestionFormProps) {
  const [question, setQuestion] = useState("");
  const [retrievalMode, setRetrievalMode] = useState<RetrievalMode>("hybrid");
  const [responseStyle, setResponseStyle] = useState<ResponseStyle>("detailed");
  const [answerModel, setAnswerModel] = useState<AnswerModel>("powerful");
  const [error, setError] = useState<string | null>(null);

  // Fail closed: if we cannot confirm a live LLM API, the control is shown but
  // locked to the default rather than offering a choice that has no effect.
  const modelSelectable = llmConfig?.configured === true;
  const effectiveAnswerModel: AnswerModel = modelSelectable ? answerModel : "powerful";
  const modelDescriptions = new Map(
    (llmConfig?.models ?? []).map((option) => [
      option.tier,
      `${option.model_name} — ${option.description}`,
    ]),
  );

  const handleSubmit = (event: React.SyntheticEvent) => {
    event.preventDefault();
    if (question.trim() === "") {
      setError("Enter a question to analyze.");
      return;
    }
    setError(null);
    onSubmit({
      question: question.trim(),
      retrieval_mode: retrievalMode,
      response_style: responseStyle,
      answer_model: effectiveAnswerModel,
    });
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      handleSubmit(event);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <Textarea
        aria-label="Question"
        placeholder="Ask a decision question grounded in this project's documents…"
        value={question}
        rows={3}
        onChange={(event) => {
          setQuestion(event.target.value);
        }}
        onKeyDown={handleKeyDown}
      />
      <div className="flex flex-wrap items-start gap-4">
        <div className="flex flex-col gap-1">
          <label className="flex items-center gap-2 text-sm">
            Retrieval
            <select
              aria-label="Retrieval mode"
              className="rounded-md border bg-transparent px-2 py-1"
              value={retrievalMode}
              onChange={(event) => {
                setRetrievalMode(event.target.value as RetrievalMode);
              }}
            >
              {RETRIEVAL_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {mode}
                </option>
              ))}
            </select>
          </label>
          <p className="text-xs text-muted-foreground">{RETRIEVAL_DESCRIPTIONS[retrievalMode]}</p>
        </div>
        <div className="flex flex-col gap-1">
          <label className="flex items-center gap-2 text-sm">
            Style
            <select
              aria-label="Response style"
              className="rounded-md border bg-transparent px-2 py-1"
              value={responseStyle}
              onChange={(event) => {
                setResponseStyle(event.target.value as ResponseStyle);
              }}
            >
              {RESPONSE_STYLES.map((style) => (
                <option key={style} value={style}>
                  {style}
                </option>
              ))}
            </select>
          </label>
          <p className="text-xs text-muted-foreground">{STYLE_DESCRIPTIONS[responseStyle]}</p>
        </div>
        <div className="flex flex-col gap-1">
          <label className="flex items-center gap-2 text-sm">
            Model
            <select
              aria-label="Model"
              aria-describedby="answer-model-description"
              className="rounded-md border bg-transparent px-2 py-1 disabled:cursor-not-allowed disabled:opacity-50"
              value={effectiveAnswerModel}
              disabled={!modelSelectable}
              onChange={(event) => {
                setAnswerModel(event.target.value as AnswerModel);
              }}
            >
              {ANSWER_MODELS.map((model) => (
                <option key={model} value={model}>
                  {model}
                </option>
              ))}
            </select>
            {!modelSelectable && (
              <Badge variant="warning" aria-hidden>
                unavailable
              </Badge>
            )}
          </label>
          {/* Associated with the select via aria-describedby rather than given
              its own landmark role, which the privacy notice already owns. */}
          <p
            id="answer-model-description"
            className={
              modelSelectable
                ? "text-xs text-muted-foreground"
                : "max-w-xs text-xs text-amber-700 dark:text-amber-300"
            }
          >
            {modelSelectable
              ? (modelDescriptions.get(effectiveAnswerModel) ??
                "Chooses which configured model writes the answer")
              : UNCONFIGURED_WARNING}
          </p>
        </div>
        <div className="ml-auto">
          <Button type="submit" disabled={disabled}>
            {disabled ? (
              "Analyzing…"
            ) : (
              <>
                Ask{" "}
                <kbd
                  className="ml-1 rounded border bg-muted px-1 text-[10px] font-sans opacity-60"
                  aria-hidden
                >
                  Ctrl+↵
                </kbd>
              </>
            )}
          </Button>
        </div>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
