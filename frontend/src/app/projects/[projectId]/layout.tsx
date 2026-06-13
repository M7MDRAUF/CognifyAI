import Link from "next/link";

import { ProjectNav } from "@/components/layout/project-nav";

export default async function ProjectLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  return (
    <div className="mx-auto w-full max-w-5xl flex-1 px-6 py-8">
      <Link href="/projects" className="text-sm text-muted-foreground hover:underline">
        ← All projects
      </Link>
      <div className="mt-4">
        <ProjectNav projectId={projectId} />
      </div>
      <div className="mt-6">{children}</div>
    </div>
  );
}
