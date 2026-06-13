import { requestJson, requestVoid } from "@/lib/api/client";
import {
  type ProjectDocument,
  type ProjectDocumentDetail,
  documentDetailSchema,
  documentListSchema,
  documentSchema,
} from "@/lib/types/document";

export function listDocuments(projectId: string): Promise<ProjectDocument[]> {
  return requestJson(`/projects/${projectId}/documents`, documentListSchema);
}

export function uploadDocument(projectId: string, file: File): Promise<ProjectDocument> {
  const form = new FormData();
  form.append("file", file);
  return requestJson(`/projects/${projectId}/documents`, documentSchema, {
    method: "POST",
    body: form,
  });
}

export function getDocument(documentId: string): Promise<ProjectDocumentDetail> {
  return requestJson(`/documents/${documentId}`, documentDetailSchema);
}

export function deleteDocument(documentId: string): Promise<void> {
  return requestVoid(`/documents/${documentId}`, { method: "DELETE" });
}

export function reindexDocument(documentId: string): Promise<ProjectDocument> {
  return requestJson(`/documents/${documentId}/reindex`, documentSchema, { method: "POST" });
}
