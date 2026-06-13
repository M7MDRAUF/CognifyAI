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
