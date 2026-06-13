import Link from "next/link";

export function HomeHero() {
  return (
    <section className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center gap-6 px-6 py-24 text-center">
      <h1 className="text-5xl font-bold tracking-tight">CognifyAI</h1>
      <p className="text-lg text-muted-foreground">
        Local-first decision intelligence. Upload your documents, ask complex questions, and get
        source-grounded recommendations with citations, risk analysis, and measurable trust metrics.
      </p>
      <Link
        href="/projects"
        className="rounded-md bg-primary px-6 py-3 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Open projects
      </Link>
    </section>
  );
}
