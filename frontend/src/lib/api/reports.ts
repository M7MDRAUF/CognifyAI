import { requestJson } from "@/lib/api/client";
import { type Report, reportSchema } from "@/lib/types/report";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export function generateReport(queryRunId: string): Promise<Report> {
  return requestJson(`/queries/${queryRunId}/reports`, reportSchema, { method: "POST" });
}

export function getReport(reportId: string): Promise<Report> {
  return requestJson(`/reports/${reportId}`, reportSchema);
}

export function reportDownloadUrl(reportId: string): string {
  return `${API_BASE_URL}/reports/${reportId}/download.md`;
}
