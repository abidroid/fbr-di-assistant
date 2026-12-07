/**
 * One assistant answer: a badge saying where it comes from, text with
 * clickable [n] (document) and [Wn] (web) citations, its sources, the
 * separate "general context" note, timings, and the chunks and web panels.
 */
import { BookOpen, FileText, Globe, Info, Lightbulb } from "lucide-react"
import { Fragment, useState, type ReactNode } from "react"

import { RetrievedChunksPanel } from "@/components/chat/RetrievedChunksPanel"
import { WebSourcesPanel } from "@/components/chat/WebSourcesPanel"
import { Badge } from "@/components/ui/badge"
import type { AskResponse, Citation, WebSource } from "@/lib/api"
import { formatPages, formatSection, webSourceId } from "@/lib/format"
import { cn } from "@/lib/utils"

/** How long a clicked source stays highlighted. */
const HIGHLIGHT_MS = 1500

/** The DOM id of source n in this answer (unique per answer). */
const sourceId = (answerId: string, n: number) => `${answerId}-source-${n}`

/**
 * Split the answer on "[n]" and "[Wn]" markers and turn each valid one into a button.
 *
 * Only numbers the backend listed become links (it already removed markers
 * pointing to nothing). Document and web markers look different, so a web
 * page can never be mistaken for one of the user's documents.
 */
function renderWithCitations(
  text: string,
  citations: Citation[],
  webSources: WebSource[],
  onCite: (n: number) => void,
  onCiteWeb: (n: number) => void,
): ReactNode[] {
  const valid = new Set(citations.map((c) => c.n))
  const validWeb = new Set(webSources.filter((w) => w.cited).map((w) => w.n))
  // split() with a capture group keeps the captured markers in the result:
  // "a [1] b [W2]" -> ["a ", "1", " b ", "W2", ""], so odd indexes are markers.
  return text.split(/\[(W?\d+)\]/g).map((part, i) => {
    if (i % 2 === 0) return <Fragment key={i}>{part}</Fragment>
    const isWeb = part.startsWith("W")
    const n = Number(isWeb ? part.slice(1) : part)
    if (!(isWeb ? validWeb : valid).has(n)) return <Fragment key={i}>[{part}]</Fragment>
    return (
      <button
        key={i}
        type="button"
        onClick={() => (isWeb ? onCiteWeb(n) : onCite(n))}
        className={cn(
          "mx-0.5 rounded px-1 align-baseline font-mono text-xs font-semibold",
          isWeb ? "bg-sky-100 text-sky-800 hover:bg-sky-200" : "bg-primary/10 text-primary hover:bg-primary/20",
        )}
        aria-label={isWeb ? `Go to web source ${n}` : `Go to source ${n}`}
      >
        [{part}]
      </button>
    )
  })
}

/** Where the answer comes from, so the user knows how far to trust it. */
function SourceBadge({ response }: { response: AskResponse }) {
  if (!response.answerable) return null
  if (response.answer_source === "web") {
    return (
      <Badge className="border-sky-200 bg-sky-100 text-sky-800">
        <Globe className="size-3" /> Answered from the web
      </Badge>
    )
  }
  return (
    <Badge variant="secondary">
      <FileText className="size-3" /> From your documents
    </Badge>
  )
}

/** The numbered list of sources behind the answer. */
function SourceList({ answerId, citations, highlighted }: { answerId: string; citations: Citation[]; highlighted: number | null }) {
  return (
    <div className="space-y-1.5">
      <p className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <BookOpen className="size-3.5" /> Sources
      </p>
      <ol className="space-y-1">
        {citations.map((c) => (
          <li
            key={c.n}
            id={sourceId(answerId, c.n)}
            className={cn(
              "rounded px-2 py-1 text-xs transition-colors",
              highlighted === c.n ? "bg-primary/15" : "bg-muted/60",
            )}
          >
            <span className="font-mono font-semibold text-primary">[{c.n}]</span>{" "}
            <span className="break-all font-medium">{c.filename}</span>
            <span className="text-muted-foreground"> · {formatPages(c.page_start, c.page_end)}</span>
            {c.section_path.length > 0 && (
              <span className="text-muted-foreground"> · {formatSection(c.section_path)}</span>
            )}
          </li>
        ))}
      </ol>
    </div>
  )
}

/** Time per pipeline stage, in seconds, in one small line. */
function TimingsLine({ timings }: { timings: AskResponse["timings_ms"] }) {
  const s = (ms: number) => `${(ms / 1000).toFixed(1)} s`
  return (
    <p className="text-[11px] text-muted-foreground">
      {s(timings.total)} total · retrieval {s(timings.retrieval)} · rerank {s(timings.rerank)} · generation{" "}
      {s(timings.generation)}
      {timings.web_search > 0 && <> · web search {s(timings.web_search)}</>}
    </p>
  )
}

/** A full answer card for one AskResponse. */
export function AnswerCard({ response }: { response: AskResponse }) {
  const [highlighted, setHighlighted] = useState<number | null>(null)
  const answerId = response.request_id

  function goToSource(n: number) {
    document.getElementById(sourceId(answerId, n))?.scrollIntoView({ behavior: "smooth", block: "nearest" })
    setHighlighted(n)
    window.setTimeout(() => setHighlighted(null), HIGHLIGHT_MS)
  }

  function goToWebSource(n: number) {
    document.getElementById(webSourceId(answerId, n))?.scrollIntoView({ behavior: "smooth", block: "nearest" })
  }

  return (
    <div className="space-y-3">
      <SourceBadge response={response} />
      {response.answerable ? (
        <p dir="auto" className="whitespace-pre-wrap text-sm leading-relaxed">
          {renderWithCitations(response.answer, response.citations, response.web_sources, goToSource, goToWebSource)}
        </p>
      ) : (
        // A refusal looks different on purpose: the user must not mistake it for an answer.
        <div className="flex gap-2 rounded-md border border-dashed bg-muted/50 p-3 text-sm text-muted-foreground">
          <Info className="mt-0.5 size-4 shrink-0" />
          <p dir="auto" className="whitespace-pre-wrap">{response.answer}</p>
        </div>
      )}

      {response.citations.length > 0 && (
        <SourceList answerId={answerId} citations={response.citations} highlighted={highlighted} />
      )}

      {response.general_context && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">
          <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-amber-800">
            <Lightbulb className="size-3.5" /> General context (not from your documents, not cited)
          </p>
          <p dir="auto" className="whitespace-pre-wrap text-amber-950">{response.general_context}</p>
        </div>
      )}

      <RetrievedChunksPanel
        chunks={response.retrieved_chunks}
        citedNumbers={new Set(response.citations.map((c) => c.n))}
      />
      {response.web_searched && (
        <WebSourcesPanel
          answerId={answerId}
          queries={response.web_queries}
          sources={response.web_sources}
          searchMs={response.timings_ms.web_search}
          defaultOpen={response.answer_source === "web"}
        />
      )}
      <TimingsLine timings={response.timings_ms} />
    </div>
  )
}
