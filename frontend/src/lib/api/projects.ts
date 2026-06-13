import { jsonInit, requestJson, requestVoid } from "@/lib/api/client";
import {
  type Project,
  type ProjectCreateInput,
  type ProjectDetail,
  projectDetailSchema,
  projectListSchema,
  projectSchema,
} from "@/lib/types/project";

export function listProjects(): Promise<Project[]> {
  return requestJson("/projects", projectListSchema);
}

export function createProject(input: ProjectCreateInput): Promise<Project> {
  return requestJson("/projects", projectSchema, jsonInit("POST", input));
}

export function getProject(projectId: string): Promise<ProjectDetail> {
  return requestJson(`/projects/${projectId}`, projectDetailSchema);
}

export function deleteProject(projectId: string): Promise<void> {
  return requestVoid(`/projects/${projectId}`, { method: "DELETE" });
}
