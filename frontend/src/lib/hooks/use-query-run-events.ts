"use client";

import { useEffect, useRef, useState } from "react";

import { subscribeToQueryEvents } from "@/lib/api/events";
import { type AgentEvent, TERMINAL_EVENT_TYPES } from "@/lib/types/events";

interface StreamState {
  runId: string | null;
  events: AgentEvent[];
  isComplete: boolean;
}

interface UseQueryRunEvents {
  events: AgentEvent[];
  isComplete: boolean;
}

/**
 * Append-only subscription to a query run's event stream (SDD 11.3). State is
 * never mutated in place; a terminal event marks the stream complete and
 * triggers the optional onComplete callback (used to refetch the final result).
 *
 * State for a new run is reset during render (the React-recommended pattern for
 * resetting on a changed prop) rather than synchronously inside the effect.
 */
export function useQueryRunEvents(
  queryRunId: string | null,
  onComplete?: () => void,
): UseQueryRunEvents {
  const [state, setState] = useState<StreamState>({
    runId: queryRunId,
    events: [],
    isComplete: false,
  });
  const completeRef = useRef(onComplete);

  useEffect(() => {
    completeRef.current = onComplete;
  }, [onComplete]);

  if (state.runId !== queryRunId) {
    setState({ runId: queryRunId, events: [], isComplete: false });
  }

  useEffect(() => {
    if (queryRunId === null) {
      return;
    }
    const seen = new Set<string>();
    const subscription = subscribeToQueryEvents(queryRunId, {
      onEvent: (event) => {
        if (seen.has(event.id)) {
          return;
        }
        seen.add(event.id);
        const terminal = TERMINAL_EVENT_TYPES.has(event.event_type);
        setState((current) =>
          current.runId === queryRunId
            ? {
                runId: current.runId,
                events: [...current.events, event],
                isComplete: current.isComplete || terminal,
              }
            : current,
        );
        if (terminal) {
          completeRef.current?.();
          subscription.close();
        }
      },
    });
    return () => {
      subscription.close();
    };
  }, [queryRunId]);

  return { events: state.events, isComplete: state.isComplete };
}
