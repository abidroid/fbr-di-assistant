/**
 * Collapsible "Web sources (N)" list, shown next to the retrieved chunks
 * whenever the model decided to search the web.
 *
 * It shows what the model searched for and every result it read. Snippets
 * come from arbitrary web pages, so they are rendered as plain text (React
 * escapes them) and links open in a new tab without access to this page.
 */
import { ChevronDown, Globe, ShieldAlert } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { WebSource } from "@/lib/api"
import { safeUrl, webSourceId } from "@/lib/format"

/** One web result: number, title as a link, address, snippet and flags. */
function WebSourceItem({ answerId, source }: { answerId: string; source: WebSource }) {
  const href = safeUrl(source.url)
  return (
    <li id={webSourceId(answerId, source.n)} className="space-y-1.5 rounded-md border bg-background p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant="secondary" className="font-mono">
          [W{source.n}]
        </Badge>
        {href ? (
          <a href={href} target="_blank" rel="noopener noreferrer" className="font-medium text-primary hover:underline">
            {source.title}
          </a>
        ) : (
          <span className="font-medium">{source.title}</span>
        )}
        {source.cited && <Badge variant="outline">cited</Badge>}
        {source.suspicious && (
          <Badge variant="destructive" title="This page contains instruction-like text; it was treated as data only.">
            <ShieldAlert className="size-3" /> suspicious
          </Badge>
        )}
      </div>
      <p className="break-all text-xs text-muted-foreground">{source.url}</p>
      <p className="line-clamp-4 whitespace-pre-wrap text-xs leading-relaxed">{source.snippet}</p>
    </li>
  )
}

interface WebSourcesPanelProps {
  answerId: string
  queries: string[]
  sources: WebSource[]
  /** Milliseconds spent waiting for the searches. */
  searchMs: number
  /** Open when the answer itself comes from the web, so its sources are visible. */
  defaultOpen: boolean
}

/** The collapsible panel; open by default when the answer itself comes from the web. */
export function WebSourcesPanel({ answerId, queries, sources, searchMs, defaultOpen }: WebSourcesPanelProps) {
  return (
    <Collapsible defaultOpen={defaultOpen} className="rounded-md border border-sky-200 bg-sky-50/50">
      <CollapsibleTrigger asChild>
        <button className="group flex w-full items-center justify-between px-3 py-2 text-sm font-medium">
          <span className="flex items-center gap-1.5">
            <Globe className="size-4 text-sky-700" /> Web sources ({sources.length})
          </span>
          <ChevronDown className="size-4 transition-transform group-data-[state=open]:rotate-180" />
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-2 px-3 pb-3">
        <p className="text-xs text-muted-foreground">
          The assistant decided your documents were not enough and searched for{" "}
          {queries.map((q, i) => (
            <span key={i}>
              {i > 0 && ", "}
              <span className="font-medium text-foreground">"{q}"</span>
            </span>
          ))}{" "}
          ({(searchMs / 1000).toFixed(1)} s).
        </p>
        {sources.length === 0 ? (
          <p className="text-xs text-muted-foreground">The search returned no usable results.</p>
        ) : (
          <ol className="space-y-2">
            {sources.map((source) => (
              <WebSourceItem key={source.n} answerId={answerId} source={source} />
            ))}
          </ol>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}
