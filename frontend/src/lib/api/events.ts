import { type AgentEvent, agentEventSchema, eventTypeSchema } from "@/lib/types/events";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export interface EventSubscription {
  close: () => void;
}

interface SubscribeHandlers {
  onEvent: (event: AgentEvent) => void;
  onError?: () => void;
}

/**
 * Subscribe to a query run's SSE stream. Each message is validated against the
 * AgentEvent schema before being delivered; malformed messages are ignored.
 */
export function subscribeToQueryEvents(
  queryRunId: string,
  handlers: SubscribeHandlers,
): EventSubscription {
  const source = new EventSource(`${API_BASE_URL}/queries/${queryRunId}/events`);

  const handleMessage = (event: MessageEvent<string>) => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(event.data);
    } catch {
      return;
    }
    const result = agentEventSchema.safeParse(parsed);
    if (result.success) {
      handlers.onEvent(result.data);
    }
  };

  // The backend emits *named* SSE events (e.g. `event: planning_started`), so a
  // generic `onmessage` handler never fires for them — `onmessage` only receives
  // unnamed `message` events. Register the handler for every known event type, and
  // keep `onmessage` as a fallback in case an unnamed event is ever sent.
  for (const eventType of eventTypeSchema.options) {
    source.addEventListener(eventType, handleMessage);
  }
  source.onmessage = handleMessage;
  source.onerror = () => {
    handlers.onError?.();
  };

  return {
    close: () => {
      source.close();
    },
  };
}
