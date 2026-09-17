import Link from "next/link";

const FEATURES = [
  {
    title: "Document ingestion",
    description:
      "Upload PDFs, DOCX, and spreadsheets. Text is extracted and chunked on the server, then " +
      "each chunk is sent to OpenAI to generate embeddings for the search index.",
  },
  {
    title: "Agentic RAG pipeline",
    description:
      "A multi-agent workflow plans, retrieves, synthesises, critiques, and assesses risk before answering.",
  },
  {
    title: "Citations and evidence",
    description:
      "Every answer is grounded in your documents with traceable citations and source snippets.",
  },
  {
    title: "Evaluation metrics",
    description:
      "Each query is automatically scored for relevance, faithfulness, citation accuracy, and hallucination risk.",
  },
] as const;

export function HomeHero() {
  return (
    <div className="mx-auto w-full max-w-4xl flex-1 px-6 py-16 flex flex-col gap-12">
      <section className="flex flex-col items-center gap-6 text-center">
        <h1 className="text-5xl font-bold tracking-tight">CognifyAI</h1>
        <p className="max-w-xl text-lg text-muted-foreground">
          Decision intelligence over your own documents. Upload them, ask complex questions, and get
          source-grounded recommendations with citations, risk analysis, and measurable trust
          metrics. Document text and questions are processed by the AI providers this deployment is
          configured with.
        </p>
        <Link
          href="/projects"
          className="rounded-md bg-primary px-6 py-3 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          Open projects
        </Link>
      </section>

      <section aria-label="Features">
        <div className="grid gap-4 sm:grid-cols-2">
          {FEATURES.map((feature) => (
            <div key={feature.title} className="rounded-lg border p-5">
              <h2 className="mb-1 text-sm font-semibold">{feature.title}</h2>
              <p className="text-sm text-muted-foreground">{feature.description}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
