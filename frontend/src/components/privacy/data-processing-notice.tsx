"use client";

import { useState, useSyncExternalStore } from "react";

import type { CapabilityStatus } from "@/lib/hooks/use-llm-config";
import type { LlmConfig } from "@/lib/types/llm";

const STORAGE_KEY = "cognify_privacy_dismissed";

/**
 * The one provider id for which nothing leaves the machine: with `LLM_PROVIDER=fake` the router
 * returns the built-in offline provider for chat *and* for embeddings
 * (`app/integrations/llm/router.py`, `embeddings()`), so no request is made at all. Every other
 * value means document text is embedded through a real API, whether or not a chat model is
 * currently selectable — which is why these notices key on the provider id and not on
 * `configured` alone.
 */
const OFFLINE_PROVIDER_ID = "fake";

/**
 * Embeddings are pinned to OpenAI regardless of the chat provider the user picks:
 * `_EMBEDDING_CAPABLE` in `app/integrations/llm/embeddings.py` is `frozenset({OPENAI})`, and
 * `LLM_EMBEDDING_PROVIDER` may not name anything outside it. `/llm/config` does not publish the
 * embedding provider, so this is the one fact here that the contract cannot tell us; if that set
 * ever widens, this name has to be published by the backend rather than assumed here.
 */
const EMBEDDING_DESTINATION = "OpenAI";

const CHAT_EGRESS =
  "Your question and the retrieved document excerpts are sent to the configured external LLM " +
  "API to produce the answer.";

const EMBEDDING_EGRESS =
  "Every chunk of every uploaded document, and your question, are sent to " +
  `${EMBEDDING_DESTINATION} to generate embeddings for indexing and search — whichever chat ` +
  "provider you select.";

const INGESTION_EGRESS =
  "Indexing a document sends the text of every one of its chunks to " +
  `${EMBEDDING_DESTINATION} to generate embeddings. This happens on every upload, whichever ` +
  "chat provider is selected.";

const CHAT_UNKNOWN =
  "Could not confirm how this deployment is configured, so your question, the retrieved " +
  "document excerpts and your document text may be sent to external APIs.";

const INGESTION_UNKNOWN =
  "Could not confirm how this deployment is configured, so indexing an uploaded document may " +
  "send its text to an external embedding API.";

interface Notice {
  text: string;
  /** Wording for the collapsed badge; must be no stronger a claim than `text`. */
  badge: string;
}

export interface DataProcessingNoticeProps {
  /** Undefined until the capability lookup succeeds. */
  llmConfig?: LlmConfig;
  capabilityStatus: CapabilityStatus;
}

/**
 * The notice to show on the chat surface, or `null` when no honest claim can be made yet.
 *
 * While the lookup is in flight we say nothing rather than flash a warning we may have to
 * retract. A failed lookup is the one case where saying nothing would be worse than hedging:
 * the query is never retried, so the user would otherwise act on silence.
 */
function chatNotice(llmConfig: LlmConfig | undefined, status: CapabilityStatus): Notice | null {
  if (status === "error") {
    return { text: CHAT_UNKNOWN, badge: "External processing unconfirmed" };
  }
  if (llmConfig === undefined || llmConfig.provider === OFFLINE_PROVIDER_ID) {
    return null;
  }
  if (!llmConfig.configured) {
    // No chat model is selectable, so only the ingestion/search half is claimed here.
    return { text: EMBEDDING_EGRESS, badge: "External embedding active" };
  }
  return { text: `${CHAT_EGRESS} ${EMBEDDING_EGRESS}`, badge: "External LLM active" };
}

function ingestionNotice(
  llmConfig: LlmConfig | undefined,
  status: CapabilityStatus,
): Notice | null {
  if (status === "error") {
    return { text: INGESTION_UNKNOWN, badge: "External processing unconfirmed" };
  }
  if (llmConfig === undefined || llmConfig.provider === OFFLINE_PROVIDER_ID) {
    return null;
  }
  return { text: INGESTION_EGRESS, badge: "External embedding active" };
}

function noopUnsubscribe() {
  return undefined;
}

// localStorage has no same-tab event subscription; we combine this with
// local React state so the badge updates immediately on dismiss.
function subscribeToStorage() {
  return noopUnsubscribe;
}

function getStorageSnapshot() {
  try {
    return localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function getStorageServerSnapshot() {
  return false;
}

function NoticeBadge({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
      {label}
    </span>
  );
}

function NoticeBox({ text, onDismiss }: { text: string; onDismiss?: () => void }) {
  return (
    <div
      role="note"
      className="flex items-start justify-between gap-4 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300"
    >
      <p>{text}</p>
      {onDismiss !== undefined && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss privacy notice"
          className="shrink-0 rounded opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          ✕
        </button>
      )}
    </div>
  );
}

/**
 * Dismissible disclosure for the chat surface (PRD 9.4).
 *
 * Shown exactly when data will leave the machine, derived from `/llm/config` — not from
 * `NEXT_PUBLIC_EVENTS_MODE`, which selects the SSE transport and says nothing about egress.
 */
export function ChatPrivacyNotice({ llmConfig, capabilityStatus }: DataProcessingNoticeProps) {
  const storedDismissed = useSyncExternalStore(
    subscribeToStorage,
    getStorageSnapshot,
    getStorageServerSnapshot,
  );
  const [localDismissed, setLocalDismissed] = useState(false);
  const dismissed = storedDismissed || localDismissed;

  const notice = chatNotice(llmConfig, capabilityStatus);
  if (notice === null) {
    return null;
  }

  const handleDismiss = () => {
    try {
      localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      /* localStorage unavailable in some restricted contexts */
    }
    setLocalDismissed(true);
  };

  if (dismissed) {
    return <NoticeBadge label={notice.badge} />;
  }
  return <NoticeBox text={notice.text} onDismiss={handleDismiss} />;
}

/**
 * The same disclosure at the point of upload, where the decision to send a document is actually
 * made. Not dismissible: it is the only notice on that surface, and it is short.
 */
export function IngestionPrivacyNotice({ llmConfig, capabilityStatus }: DataProcessingNoticeProps) {
  const notice = ingestionNotice(llmConfig, capabilityStatus);
  if (notice === null) {
    return null;
  }
  return <NoticeBox text={notice.text} />;
}
