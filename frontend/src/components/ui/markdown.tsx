import type { ComponentPropsWithoutRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

/**
 * The single markdown renderer for agent output.
 *
 * `remark-gfm` is not optional here. `react-markdown` parses CommonMark, which has no table
 * syntax, so before this every `| Field | Value |` row an agent produced reached the page as
 * literal pipe characters — and the synthesis agents emit tables constantly, because the prompt
 * asks them to lay out figures and per-row evidence.
 *
 * The `table` override exists because a `prose` table has no width constraint: a wide one from a
 * CSV row pushes the whole card sideways and the page scrolls horizontally on a phone. Wrapping
 * it keeps the overflow inside the card. `not-prose` on the wrapper stops the typography plugin
 * styling the scroll container itself; the table inside is styled explicitly, so the two do not
 * fight over borders.
 */
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("prose prose-sm dark:prose-invert max-w-none", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          table: ({ children: rows }: ComponentPropsWithoutRef<"table">) => (
            <div className="not-prose my-4 w-full overflow-x-auto rounded-lg border border-border">
              <table className="w-full border-collapse text-sm">{rows}</table>
            </div>
          ),
          thead: ({ children: head }: ComponentPropsWithoutRef<"thead">) => (
            <thead className="bg-muted/60">{head}</thead>
          ),
          th: ({ children: cell }: ComponentPropsWithoutRef<"th">) => (
            <th className="border-b border-border px-3 py-2 text-left font-semibold whitespace-nowrap">
              {cell}
            </th>
          ),
          td: ({ children: cell }: ComponentPropsWithoutRef<"td">) => (
            <td className="border-b border-border px-3 py-2 align-top last:border-b-0">{cell}</td>
          ),
          tr: ({ children: cells }: ComponentPropsWithoutRef<"tr">) => (
            <tr className="last:[&>td]:border-b-0 even:bg-muted/25">{cells}</tr>
          ),
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
