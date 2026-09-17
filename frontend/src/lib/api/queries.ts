import { jsonInit, requestJson } from "@/lib/api/client";
import {
  type QueryCreateInput,
  type QueryRun,
  type QueryRunDetail,
  queryRunDetailSchema,
  queryRunListSchema,
  queryRunSchema,
} from "@/lib/types/query";

export function submitQuery(projectId: string, input: QueryCreateInput): Promise<QueryRun> {
  return requestJson(`/projects/${projectId}/queries`, queryRunSchema, jsonInit("POST", input));
}

export function listQueries(projectId: string): Promise<QueryRun[]> {
  return requestJson(`/projects/${projectId}/queries`, queryRunListSchema);
}

export function getQueryDetail(queryRunId: string): Promise<QueryRunDetail> {
  return requestJson(`/queries/${queryRunId}`, queryRunDetailSchema);
}

/**
 * Requests cancellation of a running query. The backend answers 202 with the run row read
 * before the cancellation finishes unwinding, so the response may still say `status: "running"`
 * — treat it as an acknowledgement, not the new state. The authoritative transition arrives over
 * SSE as `workflow_cancelled`.
 */
export function cancelQuery(queryRunId: string): Promise<QueryRun> {
  return requestJson(`/queries/${queryRunId}/cancel`, queryRunSchema, { method: "POST" });
}
