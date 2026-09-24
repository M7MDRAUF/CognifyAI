import type { ComponentPropsWithoutRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

/** The element id of a citation's entry, which an in-answer `[key]` marker links to (FE-036). */
export function citationAnchorId(citationKey: string): string {
  return `citation-${citationKey.toLowerCase().replace(/[^a-z0-9_-]+/g, "-")}`;
}

/** The parts of an mdast node this file reads or builds. */
interface MdNode {
  type: string;
  value?: string;
  url?: string;
  children?: MdNode[];
}

const MARKER = /\[([^[\]\n]+)\]/g;

export type MarkerSegment = { text: string } | { text: string; citationKey: string };

/** `value` split into plain text and the `[key]` markers that name one of `keys`. */
export function citationMarkerSegments(value: string, keys: ReadonlySet<string>): MarkerSegment[] {
  const segments: MarkerSegment[] = [];
  let last = 0;
  for (const match of value.matchAll(MARKER)) {
    const key = match[1];
    if (key === undefined || !keys.has(key)) {
      continue;
    }
    if (match.index > last) {
      segments.push({ text: value.slice(last, match.index) });
    }
    segments.push({ text: match[0], citationKey: key });
    last = match.index + match[0].length;
  }
  if (last < value.length) {
    segments.push({ text: value.slice(last) });
  }
  return segments;
}

/** Split a text node so every `[key]` naming a citation becomes a link to that citation. */
function splitMarkers(value: string, keys: ReadonlySet<string>): MdNode[] {
  return citationMarkerSegments(value, keys).map((segment) =>
    "citationKey" in segment
      ? {
          type: "link",
          url: `#${citationAnchorId(segment.citationKey)}`,
          children: [{ type: "text", value: segment.text }],
        }
      : { type: "text", value: segment.text },
  );
}

function linkMarkers(node: MdNode, keys: ReadonlySet<string>): void {
  // Existing links and code keep their text as written.
  if (node.children === undefined || node.type === "link" || node.type === "linkReference") {
    return;
  }
  node.children = node.children.flatMap((child) => {
    if (child.type === "text" && child.value !== undefined) {
      return splitMarkers(child.value, keys);
    }
    linkMarkers(child, keys);
    return [child];
  });
}

/**
 * A remark step linking in-answer citation markers to their entries. It builds mdast link nodes,
 * never raw HTML, so the renderer's sanitising stays in force (the card's hard stop).
 */
function linkCitationMarkers(keys: ReadonlySet<string>) {
  return () => (tree: MdNode) => {
    linkMarkers(tree, keys);
  };
}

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
const HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6"] as const;

/**
 * Heading overrides that shift every level down by `offset` (h1 + 3 = h4), capped at h6, so a
 * document's own "#" does not become a page's second h1 (FE-033).
 */
function shiftedHeadings(offset: number) {
  return Object.fromEntries(
    HEADING_TAGS.map((tag, index) => {
      const Shifted = HEADING_TAGS[Math.min(index + offset, HEADING_TAGS.length - 1)] ?? "h6";
      return [
        tag,
        ({ children: content }: ComponentPropsWithoutRef<"h1">) => <Shifted>{content}</Shifted>,
      ];
    }),
  );
}

interface MarkdownProps {
  children: string;
  className?: string;
  /** Levels to shift the document's headings down by, when it renders under a heading. */
  headingOffset?: number;
  /** Citation keys whose `[key]` markers link to their entries on the same page. */
  citationKeys?: readonly string[];
}

export function Markdown({ children, className, citationKeys, headingOffset = 0 }: MarkdownProps) {
  const remarkPlugins =
    citationKeys === undefined || citationKeys.length === 0
      ? [remarkGfm]
      : [remarkGfm, linkCitationMarkers(new Set(citationKeys))];
  return (
    <div className={cn("prose prose-sm dark:prose-invert max-w-none", className)}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        components={{
          ...(headingOffset > 0 ? shiftedHeadings(headingOffset) : {}),
          table: ({ children: rows }: ComponentPropsWithoutRef<"table">) => (
            <div className="not-prose my-4 w-full overflow-x-auto rounded-lg border border-border">
              <table className="w-full border-collapse text-sm">{rows}</table>
            </div>
          ),
          thead: ({ children: head }: ComponentPropsWithoutRef<"thead">) => (
            <thead className="bg-muted/60">{head}</thead>
          ),
          // `style` carries the column's GFM alignment (`|--:|`) as `text-align` (FE-038).
          th: ({ children: cell, style }: ComponentPropsWithoutRef<"th">) => (
            <th
              style={style}
              className="border-b border-border px-3 py-2 text-left font-semibold whitespace-nowrap"
            >
              {cell}
            </th>
          ),
          td: ({ children: cell, style }: ComponentPropsWithoutRef<"td">) => (
            <td
              style={style}
              className="border-b border-border px-3 py-2 align-top last:border-b-0"
            >
              {cell}
            </td>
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
