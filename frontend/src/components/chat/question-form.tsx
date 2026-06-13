"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { QueryCreateInput, ResponseStyle, RetrievalMode } from "@/lib/types/query";

const RETRIEVAL_MODES: RetrievalMode[] = ["hybrid", "semantic", "lexical"];
const RESPONSE_STYLES: ResponseStyle[] = ["detailed", "concise"];

interface QuestionFormProps {
  disabled: boolean;
  onSubmit: (input: QueryCreateInput) => void;
}

export function QuestionForm({ disabled, onSubmit }: QuestionFormProps) {
  const [question, setQuestion] = useState("");
  const [retrievalMode, setRetrievalMode] = useState<RetrievalMode>("hybrid");
  const [responseStyle, setResponseStyle] = useState<ResponseStyle>("detailed");
  const [error, setError] = useState<string | null>(null);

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
    });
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
      />
      <div className="flex flex-wrap items-center gap-4">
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
        <Button type="submit" disabled={disabled}>
          {disabled ? "Analyzing…" : "Ask"}
        </Button>
      </div>
      {error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
