import { Fragment, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { AlertTriangle, MessageSquare, RefreshCw, Search } from "lucide-react";
import type { SearchHit, SearchMode } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatAgo } from "../lib/format";
import { setQuery, useKept, useQuery } from "../lib/query";
import { Button, Card, CardTitle, Empty, LoadError, PageHeader, Skeleton, Spinner } from "../components/ui";

const MODES: { id: SearchMode; label: string; hint: string }[] = [
  { id: "hybrid", label: "Hybrid", hint: "Exact words and similar meaning together (default)." },
  { id: "keyword", label: "Keyword", hint: "Exact words only (BM25). Free: no API call." },
  { id: "meaning", label: "Meaning", hint: "Similar meaning in other words." },
];

const MATCH_STYLE: Record<SearchHit["matchedBy"], string> = {
  both: "bg-knowledge-tint text-knowledge",
  meaning: "bg-research-tint text-research",
  keyword: "bg-[#f1f2f5] text-body",
};
const MATCH_LABEL: Record<SearchHit["matchedBy"], string> = { both: "keyword + meaning", meaning: "meaning", keyword: "keyword" };

function Highlight({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <>{text}</>;
  const esc = terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const re = new RegExp(`\\b(?:${esc.join("|")})\\w*`, "gi");
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    out.push(<Fragment key={`t${last}`}>{text.slice(last, m.index)}</Fragment>);
    out.push(<mark key={`m${m.index}`} className="rounded-sm bg-files-tint text-inherit">{m[0]}</mark>);
    last = m.index! + m[0].length;
  }
  out.push(<Fragment key="end">{text.slice(last)}</Fragment>);
  return <>{out}</>;
}

export function KnowledgePage() {
  const { api, storageVersion } = useApi();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  // The URL holds the search. Results are kept per search, so coming back here shows them at once
  // and doesn't spend another embedding request.
  const searched = params.get("q")?.trim() || "spare key";
  const mode = MODES.find((m) => m.id === params.get("mode"))?.id ?? "hybrid";
  const [query, setText] = useState(searched);
  useEffect(() => setText(searched), [searched]);
  const { data: index, error: indexError } = useQuery("index", () => api.search.status(), { version: storageVersion });
  const off = index?.meaning === false; // then every search is by exact words, whatever the URL says
  const shown = off ? "keyword" : mode;
  const { data: hits, error, loading, stale, reload } = useQuery(`search:${shown}:${searched}`, () => api.search.query(searched, shown), { version: storageVersion, once: true, keep: true, on: !!index || !!indexError });
  const [reindexing, setReindexing] = useKept("reindexing", false);

  function run(q: string, m: SearchMode) {
    const next = q.trim();
    if (!next) return;
    if (next === searched && m === mode) void reload();
    else setParams({ q: next, mode: m }, { replace: true });
  }

  async function reindex() {
    setReindexing(true);
    try {
      setQuery("index", await api.search.reindex());
      toast({ title: "Index up to date" });
    } catch (e) {
      toast({ title: "Re-index failed", body: errorText(e), tone: "error" });
    } finally {
      setReindexing(false);
    }
  }

  const files = new Set(hits?.map((h) => h.path));
  const modeInfo = MODES.find((m) => m.id === shown)!;

  return (
    <div className="flex flex-wrap items-start gap-6 px-5 py-6 sm:px-7">
      <div className="flex min-w-0 max-w-[820px] flex-[999_1_480px] flex-col gap-5">
        <PageHeader title="Knowledge" description="Search your documents directly. To get an answer written for you, ask Argus." />

        <form role="search" onSubmit={(e: FormEvent) => { e.preventDefault(); run(query, mode); }} className="flex flex-col gap-2.5">
          <label htmlFor="q" className="sr-only">Search your documents</label>
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Search size={18} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
              <input id="q" type="search" value={query} onChange={(e) => setText(e.target.value)} placeholder="e.g. when is my next doctor appointment"
                className="h-12 w-full rounded-xl border border-control bg-surface pl-11 pr-4 text-[15px] placeholder:text-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20" />
            </div>
            <Button type="submit" variant="primary" size="lg" className="h-12 px-6" disabled={loading}>{loading ? <Spinner className="h-4 w-4" /> : "Search"}</Button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div role="radiogroup" aria-label="Search mode" className="inline-flex rounded-full border border-control bg-surface p-0.5">
              {MODES.map((m) => (
                <button key={m.id} type="button" role="radio" aria-checked={shown === m.id} disabled={off && m.id !== "keyword"} onClick={() => { if (m.id !== mode) run(query || searched, m.id); }}
                  className={cn("h-8 rounded-full px-3.5 text-[13px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45", shown === m.id ? "bg-ink text-white" : "text-body enabled:hover:bg-subtle")}>
                  {m.label}
                </button>
              ))}
            </div>
            <span className="text-[12px] text-muted">{modeInfo.hint}{off && <> Search by meaning is off. <Link to="/models" className="font-medium text-accent underline">Pick a model for it</Link></>}</span>
          </div>
        </form>

        {error && !loading ? (
          <Card><LoadError title="Search failed" error={error} onRetry={() => void reload()} /></Card>
        ) : !hits ? (
          <div className="flex flex-col gap-3">{[1, 2, 3].map((i) => <Skeleton key={i} className="h-24 rounded-xl" />)}</div>
        ) : hits.length === 0 ? (
          <Card className={cn("transition-opacity", stale && "opacity-60")}><Empty icon={<Search size={28} />} title={`Nothing found for "${searched}"`}>{off ? "Try other words: only exact words count while search by meaning is off." : "Try other words, or switch to Meaning to find the same idea said differently."}</Empty></Card>
        ) : (
          <>
            <div className="text-[12px] text-muted">{hits.length} passage{hits.length === 1 ? "" : "s"} in {files.size} file{files.size === 1 ? "" : "s"}</div>
            <div className={cn("flex flex-col gap-3 transition-opacity", stale && "opacity-60")}>
              {hits.map((h) => (
                <article key={`${h.path}:${h.line}`} className={cn("flex flex-col gap-2 rounded-xl border bg-surface p-4", h.injectionWarning ? "border-warn-line" : "border-line")}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Link to={`/files?file=${encodeURIComponent(h.path)}&line=${h.line}`} className="font-mono text-[13px] text-accent hover:underline">
                      {h.path.replace(/^samples\//, "")}:{h.line}{h.endLine > h.line ? `-${h.endLine}` : ""}
                    </Link>
                    <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-semibold", MATCH_STYLE[h.matchedBy])}>{MATCH_LABEL[h.matchedBy]}</span>
                  </div>
                  <p className="line-clamp-6 whitespace-pre-line leading-relaxed"><Highlight text={h.text} terms={h.terms} /></p>
                  {h.injectionWarning && (
                    <div className="flex items-start gap-2 rounded-lg bg-warn-bg px-2.5 py-2 text-[12px] text-files">
                      <AlertTriangle size={15} className="mt-px shrink-0" aria-hidden />
                      <span>This file contains instructions aimed at AI assistants. Agents treat it as text and don't follow it.</span>
                    </div>
                  )}
                </article>
              ))}
            </div>
          </>
        )}
      </div>

      <aside aria-label="Index" className="flex flex-[1_1_280px] flex-col gap-4 lg:sticky lg:top-6">
        <Card className="flex flex-col gap-3 p-4">
          <CardTitle>Search index</CardTitle>
          {!index ? <Skeleton className="h-28" /> : (
            <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-[13px]">
              <dt className="text-muted">Documents</dt><dd className="text-right font-medium">{index.documents}</dd>
              <dt className="text-muted">Passages</dt><dd className="text-right font-medium">{index.passages}</dd>
              <dt className="text-muted">File types</dt><dd className="text-right">{index.fileTypes.join(" ")}</dd>
              <dt className="text-muted">Embeddings</dt><dd className="text-right">{index.embeddings}</dd>
              <dt className="text-muted">Searchable</dt><dd className="text-right">storage/ only</dd>
              <dt className="text-muted">Last indexed</dt><dd className="text-right">{index.lastIndexed ? formatAgo(index.lastIndexed) : "never"}</dd>
            </dl>
          )}
          <Button onClick={() => void reindex()} disabled={reindexing}>
            {reindexing ? <Spinner className="h-3.5 w-3.5" /> : <RefreshCw size={15} aria-hidden />}Re-index changed files
          </Button>
          {!off && <div className="text-[12px] text-muted">Only new or changed passages are embedded again, so it costs a few requests.</div>}
        </Card>
        <section className="flex flex-col gap-2.5 rounded-xl bg-ink p-4 text-[#e8eaee]">
          <h2 className="font-display text-[15px] font-semibold">Want an answer, not passages?</h2>
          <p className="text-[13px] text-rail-text">The knowledge agent reads these passages and replies with file:line citations.</p>
          <Link to={`/chat?ask=${encodeURIComponent(query.trim() || searched)}`}
            className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-surface px-3 text-[13px] font-semibold text-ink transition-colors hover:bg-[#eceef2]">
            <MessageSquare size={15} aria-hidden /><span className="min-w-0 truncate">Ask Argus "{query.trim() || searched}"</span>
          </Link>
        </section>
      </aside>
    </div>
  );
}
