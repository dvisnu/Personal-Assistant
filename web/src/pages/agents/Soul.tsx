import { Fragment, type ReactNode } from "react";
import { Code } from "../../components/ui";
import { cn } from "../../lib/format";

/** Inline `code` and **bold** inside one line of SOUL.md. */
function inline(text: string): ReactNode {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((p, i) =>
    p.length > 2 && p.startsWith("`") ? <Code key={i}>{p.slice(1, -1)}</Code>
    : p.startsWith("**") ? <b key={i} className="font-semibold">{p.slice(2, -2)}</b>
    : <Fragment key={i}>{p}</Fragment>);
}

interface Item { text: string; under: string[] }

/** Just enough Markdown for SOUL.md files: headings, bullets (one level deep), numbered steps, paragraphs. */
export function Soul({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: Item[] } | null = null;
  const flush = () => {
    if (!list) return;
    const L = list.ordered ? "ol" : "ul";
    blocks.push(
      <L key={blocks.length} className={cn("flex flex-col gap-1.5 pl-5 marker:text-muted", list.ordered ? "list-decimal" : "list-disc")}>
        {list.items.map((t, i) => <li key={i}>{inline(t.text)}{t.under.length > 0 && <ul className="mt-1.5 flex list-disc flex-col gap-1.5 pl-5">{t.under.map((u, j) => <li key={j}>{inline(u)}</li>)}</ul>}</li>)}
      </L>,
    );
    list = null;
  };
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)/), num = line.match(/^\s*\d+\.\s+(.*)/);
    // A bullet further in belongs to the point above it, so the numbers around it go on counting.
    if (bullet && list && /^\s{2,}/.test(line)) { list.items.at(-1)!.under.push(bullet[1]); continue; }
    if (bullet || num) {
      if (list && list.ordered !== !!num) flush();
      list ??= { ordered: !!num, items: [] };
      list.items.push({ text: (bullet ?? num)![1], under: [] });
      continue;
    }
    if (/^\s+\S/.test(line) && list) { // the rest of a long line
      const it: Item = list.items.at(-1)!;
      if (it.under.length) it.under[it.under.length - 1] += ` ${line.trim()}`; else it.text += ` ${line.trim()}`;
      continue;
    }
    flush();
    if (!line) continue;
    const heading = line.match(/^(#{1,4}) (.*)/);
    if (heading) blocks.push(heading[1] === "#" ? <h3 key={blocks.length} className="text-[18px] font-semibold text-ink">{heading[2]}</h3> : <h4 key={blocks.length} className="mt-2.5 text-[15px] font-semibold text-ink">{heading[2]}</h4>);
    else blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="flex flex-col gap-2.5 leading-relaxed text-body [overflow-wrap:anywhere]">{blocks}</div>;
}
