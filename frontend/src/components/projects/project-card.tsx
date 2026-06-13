import Link from "next/link";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime } from "@/lib/utils/dates";
import type { Project } from "@/lib/types/project";

import { DeleteProjectDialog } from "./delete-project-dialog";

export function ProjectCard({ project }: { project: Project }) {
  return (
    <Card className="flex flex-col">
      <CardHeader>
        <CardTitle>
          <Link href={`/projects/${project.id}`} className="hover:underline">
            {project.name}
          </Link>
        </CardTitle>
        <CardDescription>
          {project.domain === "" ? "No domain set" : project.domain}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-between gap-4">
        <p className="text-sm text-muted-foreground line-clamp-3">
          {project.description === "" ? "No description provided." : project.description}
        </p>
        <div className="flex items-center justify-between">
          <span className="text-xs text-muted-foreground">
            Created {formatDateTime(project.created_at)}
          </span>
          <DeleteProjectDialog projectId={project.id} projectName={project.name} />
        </div>
      </CardContent>
    </Card>
  );
}
