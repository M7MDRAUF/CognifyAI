import { type AgentEvent, agentEventSchema } from "@/lib/types/events";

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
