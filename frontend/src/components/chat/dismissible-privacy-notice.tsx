"use client";

import { useState, useSyncExternalStore } from "react";

const EVENTS_MODE = process.env.NEXT_PUBLIC_EVENTS_MODE ?? "sse";
const STORAGE_KEY = "cognify_privacy_dismissed";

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

export function DismissiblePrivacyNotice() {
  const storedDismissed = useSyncExternalStore(
    subscribeToStorage,
    getStorageSnapshot,
    getStorageServerSnapshot,
  );
  const [localDismissed, setLocalDismissed] = useState(false);
  const dismissed = storedDismissed || localDismissed;

  if (EVENTS_MODE === "off") {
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
    return (
      <span className="inline-flex items-center rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-300">
        External LLM active
      </span>
    );
  }

  return (
    <div
      role="note"
      className="flex items-start justify-between gap-4 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300"
    >
      <p>
        Your question and retrieved document excerpts are sent to the configured external LLM API to
        produce the answer. Your documents remain local.
      </p>
      <button
        type="button"
        onClick={handleDismiss}
        aria-label="Dismiss privacy notice"
        className="shrink-0 rounded opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        ✕
      </button>
    </div>
  );
}
