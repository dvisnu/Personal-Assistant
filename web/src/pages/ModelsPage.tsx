import { useNavigate } from "react-router";
import { AlertTriangle, Check, ChevronDown, FlaskConical } from "lucide-react";
import type { AgentId, AgentModels, ModelInfo, ModelsState } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatAgo, formatWhen } from "../lib/format";
import { setQuery, useKept, usePoll, useQuery } from "../lib/query";
import { ProviderKeys } from "../components/ProviderKeys";
import { AGENT_DOT, AGENT_TEXT, Button, Card, CardTitle, inputClass, LoadError, PageHeader, Skeleton, Spinner } from "../components/ui";

interface Draft { agents: Partial<Record<AgentId, string[]>>; embedding?: string }
const EMPTY: Draft = { agents: {} };
const SLOTS = ["Model", "Backup", "Second backup"];

const money = (n: number) => `$${Number.isInteger(n) ? n : n.toFixed(2)}`;
const price = (m: ModelInfo) => !m.price ? "Free tier" : m.price.out === undefined ? money(m.price.in) : `${money(m.price.in)} / ${money(m.price.out)}`;
const size = (n?: number | null) => !n ? "" : n >= 1_000_000 ? `${n / 1_000_000}M` : `${Math.round(n / 1000)}K`;
/** Always MAX slots, "" = none, so each dropdown has a fixed place. */
const slots = (ids: string[], max: number) => Array.from({ length: max }, (_, i) => ids[i] ?? "");
const packed = (ids: string[]) => ids.filter(Boolean);
const same = (a: string[], b: string[]) => packed(a).join("|") === packed(b).join("|");

function ModelSelect({ label, value, models, optional, empty = "Pick a model", disabled, onChange }: {
  label: string; value: string; models: ModelInfo[]; optional?: boolean; empty?: string; disabled?: boolean; onChange: (id: string) => void;
}) {
  const groups = [...new Set(models.map((m) => m.providerLabel))];
  return (
    <div className="relative">
      <select
        aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}
        className={cn(inputClass, "cursor-pointer appearance-none truncate pr-8 text-[13px] disabled:cursor-not-allowed disabled:opacity-60", !value && "text-muted")}
      >
        {optional ? <option value="">None</option> : !value && <option value="" disabled>{empty}</option>}
        {groups.map((g) => {
          const list = models.filter((m) => m.providerLabel === g);
          return (
            <optgroup key={g} label={list[0].ready ? g : `${g} (connect it first)`}>
              {list.map((m) => <option key={m.id} value={m.id} disabled={!m.ready && m.id !== value}>{m.name} · {m.short}</option>)}
            </optgroup>
          );
        })}
      </select>
      <ChevronDown size={15} className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
    </div>
  );
}

function CheckResult({ model }: { model: ModelInfo }) {
  if (!model.ready) return <span className="text-muted">Needs a key</span>;
  if (!model.check) return <span className="text-muted">Not tested yet</span>;
  return model.check.ok
    ? <span className="inline-flex items-center gap-1.5 text-knowledge"><Check size={14} aria-hidden />Works · {formatAgo(model.check.at)}</span>
    : <span className="flex items-start gap-1.5 text-danger"><AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden /><span className="min-w-0 break-words">{model.check.detail}</span></span>;
}

/** What still has to happen before the rest of Argus works. */
function SetupSteps({ state, unpicked, embeddingPicked }: { state: ModelsState; unpicked: string[]; embeddingPicked: boolean }) {
  const save = "Picked. Press Save to use it.";
  const steps = [
    { done: state.providers.some((p) => p.connected), label: "Connect at least one company", detail: "Under Keys. Google, NVIDIA and OpenRouter are free, AWS is paid." },
    { done: state.agents.every((a) => a.models.length), label: "Pick a model for every agent", detail: unpicked.length ? `Still without one: ${unpicked.join(", ")}.` : save },
    { done: state.embedding !== null, label: "Decide on search by meaning", detail: embeddingPicked ? save : "Pick a model for it, or turn it off." },
  ];
  return (
    <Card className="flex flex-col gap-3 p-5" aria-label="Set up Argus">
      <div>
        <CardTitle>Set up Argus</CardTitle>
        <p className="text-[13px] text-muted">{steps.every((s) => s.done) ? "Everything is picked, but a key is missing for a model in use. Connect that company again, or pick another model." : "Chat and the other screens open once these are done and saved."}</p>
      </div>
      <ol className="flex flex-col gap-2.5">
        {steps.map((s, i) => (
          <li key={s.label} className="flex items-start gap-3 text-[13px]">
            <span className={cn("grid h-6 w-6 shrink-0 place-items-center rounded-full text-[12px] font-semibold", s.done ? "bg-knowledge-tint text-knowledge" : "bg-ground text-body")}>{s.done ? <Check size={14} aria-label="Done" /> : i + 1}</span>
            <span className="min-w-0 pt-0.5"><b className={s.done ? "font-medium text-muted" : undefined}>{s.label}</b>{!s.done && s.detail && <span className="block text-muted">{s.detail}</span>}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}

/** $12.34, but small amounts keep the digits that matter: $0.0312 */
const spent = (n: number) => n > 0 && n < 0.0001 ? "< $0.0001" : `$${n.toFixed(n >= 1 || n === 0 ? 2 : 4)}`;
const whole = (n: number) => n.toLocaleString("en-US");

function CostsCard({ version }: { version: unknown }) {
  const { api } = useApi();
  const { data: costs, error, reload } = useQuery("models.costs", () => api.models.costs(), { version });
  usePoll(reload, 10_000); // chats running meanwhile add to it
  const cell = "border-t border-line-soft px-3.5 py-3";
  const head = "border-t border-line bg-subtle px-3.5 py-2.5 font-semibold";
  const tokens = "hidden sm:table-cell"; // on a phone only the cost has to fit
  if (!costs) return error ? <LoadError title="Couldn't load the AWS costs" error={error} onRetry={() => void reload()} /> : <Skeleton className="h-40" />;
  return (
    <section aria-label="AWS costs" className="overflow-x-auto rounded-xl border border-line bg-surface">
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 py-4">
        <div className="min-w-0 flex-[1_1_320px]">
          <CardTitle>AWS costs, all time</CardTitle>
          <p className="text-[13px] text-muted">The tokens AWS counted for each finished call, times AWS's list price, before tax and credits. Deleting a chat doesn't change it.</p>
        </div>
        <div className="text-right">
          <div className="text-[24px] font-semibold leading-tight tabular-nums">{spent(costs.total)}</div>
          {costs.since && <div className="text-[12px] text-muted">since {formatWhen(costs.since)}</div>}
        </div>
      </div>
      {error && <div role="alert" className="px-5 pb-3 text-[12px] text-danger">Couldn't refresh: {error}</div>}
      {costs.models.length === 0 ? <p className="border-t border-line-soft px-5 py-4 text-[13px] text-muted">No AWS calls yet.</p> : (
        <table className="w-full border-separate border-spacing-0 text-[13px] tabular-nums">
          <thead>
            <tr className="text-right text-[12px] text-muted">
              <th scope="col" className={cn(head, "pl-5 text-left")}>Model</th>
              <th scope="col" className={head}>Calls</th>
              <th scope="col" className={cn(head, tokens)}>Tokens read</th>
              <th scope="col" className={cn(head, tokens)}>Tokens written</th>
              <th scope="col" className={cn(head, "pr-5")}>Cost</th>
            </tr>
          </thead>
          <tbody className="text-right">
            {costs.models.map((m) => (
              <tr key={m.model}>
                <th scope="row" className={cn(cell, "pl-5 text-left font-medium")}>{m.name}</th>
                <td className={cn(cell, "text-muted")}>{whole(m.calls)}</td>
                <td className={cn(cell, tokens, "text-muted")}>{whole(m.read)}</td>
                <td className={cn(cell, tokens, "text-muted")}>{whole(m.written)}</td>
                <td className={cn(cell, "pr-5 font-medium")}>{m.unpriced === m.calls ? "Unknown" : spent(m.cost)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="text-right font-semibold">
            <tr>
              <th scope="row" className="border-t border-line px-3.5 py-3 pl-5 text-left">Total</th>
              <td className="border-t border-line px-3.5 py-3">{whole(costs.calls)}</td>
              <td className={cn("border-t border-line px-3.5 py-3", tokens)}>{whole(costs.models.reduce((n, m) => n + m.read, 0))}</td>
              <td className={cn("border-t border-line px-3.5 py-3", tokens)}>{whole(costs.models.reduce((n, m) => n + m.written, 0))}</td>
              <td className="border-t border-line px-3.5 py-3 pr-5">{spent(costs.total)}</td>
            </tr>
          </tfoot>
        </table>
      )}
      {costs.unpriced > 0 && <p className="border-t border-line-soft px-5 py-3 text-[12px] text-files">{costs.unpriced === 1 ? "1 call isn't" : `${whole(costs.unpriced)} calls aren't`} in the total: AWS didn't report the tokens, or the price isn't known.</p>}
    </section>
  );
}

export function ModelsPage() {
  const { api, refreshStatus } = useApi();
  const toast = useToast();
  const navigate = useNavigate();
  const { data: state, error, reload } = useQuery("models", () => api.models.state());
  // Kept above the page: half-made choices and a running save survive a look at another screen.
  const [draft, setDraft] = useKept<Draft>("models.draft", EMPTY);
  const [busy, setBusy] = useKept<"save" | "test" | null>("models.busy", null);
  const [failed, setFailed] = useKept<Record<string, string>>("models.failed", {});

  if (error && !state) return <LoadError title="Couldn't load the models" error={error} onRetry={() => void reload()} />;
  if (!state) return <div className="flex flex-col gap-5 px-5 py-6 sm:px-7"><PageHeader title="Models" /><Skeleton className="h-28" /><Skeleton className="h-96" /></div>;

  const max = state.maxModels;
  const onState = (s: ModelsState) => { setQuery("models", s); if (s.ready !== state.ready) void refreshStatus(); };
  const byId = new Map(state.chat.map((m) => [m.id, m]));
  const chosen = (a: AgentModels) => draft.agents[a.id] ?? slots(a.models, max);
  const changed = state.agents.filter((a) => draft.agents[a.id] && !same(draft.agents[a.id]!, a.models) && draft.agents[a.id]![0]);
  const embedding = draft.embedding ?? state.embedding ?? "";
  const newEmbedding = !!draft.embedding && draft.embedding !== state.embedding;
  const count = changed.length + (newEmbedding ? 1 : 0);

  function pick(a: AgentModels, slot: number, id: string) {
    const next = [...chosen(a)];
    const other = next.indexOf(id);
    if (id && other >= 0 && other !== slot) next[other] = next[slot]; // already used in another place: swap them
    next[slot] = id;
    const main = next[0];
    setDraft({ ...draft, agents: { ...draft.agents, [a.id]: [main, ...slots(packed(next.slice(1)), max - 1)] } });
  }

  /** Setting up nine agents one by one is a chore: one model for all that have none. */
  const empty = state.agents.filter((a) => !chosen(a)[0]);
  function fill(id: string) {
    setDraft({ ...draft, agents: { ...draft.agents, ...Object.fromEntries(empty.map((a) => [a.id, slots([id], max)])) } });
  }

  async function save() {
    setBusy("save");
    setFailed({});
    try {
      const next = await api.models.save(Object.fromEntries(changed.map((a) => [a.id, packed(draft.agents[a.id]!)])), newEmbedding ? draft.embedding : undefined);
      onState(next);
      const errors = next.errors ?? {};
      setFailed(errors);
      // keep only what didn't go through, so it can be tried again
      setDraft({ agents: Object.fromEntries(Object.entries(draft.agents).filter(([id]) => errors[id])), embedding: errors.embedding ? draft.embedding : undefined });
      const n = Object.keys(errors).length;
      toast(n ? { title: n === 1 ? "One change wasn't saved" : `${n} changes weren't saved`, body: Object.values(errors)[0], tone: "error" } : next.ready && !state!.ready
        ? { title: "Argus is ready", body: "You can change all of this here at any time.", action: { label: "Open chat", run: () => void navigate("/chat") } }
        : { title: "Saved", body: "Used from your next message." });
    } catch (e) {
      toast({ title: "Couldn't save the models", body: errorText(e), tone: "error" });
      await reload();
    } finally {
      setBusy(null);
    }
  }

  async function test() {
    setBusy("test");
    try {
      onState(await api.models.test());
    } catch (e) {
      toast({ title: "Couldn't test the models", body: errorText(e), tone: "error" });
    } finally {
      setBusy(null);
    }
  }

  const cell = "border-b border-line-soft px-3.5 py-3 group-last:border-0";
  const head = "border-b border-line bg-subtle px-3.5 py-2.5 font-semibold";
  return (
    <div className="flex flex-col gap-5 px-5 py-6 sm:px-7">
      <PageHeader title="Models" description="Pick the AI model each agent uses. If it's down, its backups take over in order." />

      {!state.ready && <SetupSteps state={state} unpicked={empty.map((a) => a.name)} embeddingPicked={!!embedding} />}
      <ProviderKeys state={state} onState={onState} />

      <section aria-label="Model per agent" className="overflow-x-auto rounded-xl border border-line bg-surface">
        {empty.length > 1 && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-3 text-[13px]">
            <span>{empty.length} agents have no model yet. Use the same one for all of them:</span>
            <div className="w-full max-w-[300px]"><ModelSelect label="Model for every agent without one" value="" models={state.chat} disabled={busy === "save"} onChange={fill} /></div>
          </div>
        )}
        <table className="w-full min-w-[820px] border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr className="text-left text-[12px] text-muted">
              <th scope="col" className={cn(head, "w-[16%]")}>Agent</th>
              {SLOTS.slice(0, max).map((s) => <th key={s} scope="col" className={cn(head, "w-[28%]")}>{s}</th>)}
            </tr>
          </thead>
          <tbody>
            {state.agents.map((a) => {
              const ids = chosen(a);
              const dirty = changed.includes(a);
              return (
                <tr key={a.id} className="group align-top">
                  <th scope="row" className={cn(cell, "text-left font-normal")}>
                    <div className="flex min-h-10 flex-col justify-center">
                      <div className="flex items-center gap-2"><span className={cn("h-2 w-2 shrink-0 rounded-full", AGENT_DOT[a.id])} aria-hidden /><b className={AGENT_TEXT[a.id]}>{a.name}</b></div>
                      {dirty && <span className="pl-4 text-[12px] text-files">Not saved</span>}
                    </div>
                  </th>
                  {ids.map((id, i) => (
                    <td key={i} className={cn(cell, "max-w-0")}>
                      <ModelSelect
                        label={`${a.name}: ${SLOTS[i].toLowerCase()}`} value={id} models={state.chat} optional={i > 0}
                        disabled={busy === "save" || (i > 0 && !ids[i - 1])} onChange={(v) => pick(a, i, v)}
                      />
                      {i === 0 && failed[a.id] && <div role="alert" className="mt-1.5 break-words text-[12px] text-danger">{failed[a.id]}</div>}
                      {byId.get(id)?.check?.ok === false && <div className="mt-1.5 text-[12px] text-danger">Didn't answer the last test</div>}
                      {a.readsYourFiles && byId.get(id)?.privacy && <div className="mt-1.5 text-[12px] text-files">This agent reads your files. {byId.get(id)!.privacy}</div>}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <Card className="flex flex-col gap-3 p-5">
        <div>
          <CardTitle>Search by meaning</CardTitle>
          <p className="text-[13px] text-muted">The embedding model turns your documents into numbers, so the knowledge agent can find text that means the same. After a change, all your documents are sent to the new one once. Turned off, only exact words are found and nothing is sent.</p>
        </div>
        <div role="radiogroup" aria-label="Embedding model" className="flex flex-wrap gap-3">
          {state.embeddings.map((m) => (
            <label key={m.id} className={cn("flex min-w-0 flex-[1_1_260px] items-start gap-3 rounded-lg border p-3.5 text-[13px]", embedding === m.id ? "border-accent bg-accent/5" : "border-line", m.ready ? "cursor-pointer hover:bg-subtle" : "opacity-60")}>
              <input type="radio" name="embedding" className="mt-0.5 h-4 w-4 accent-[var(--color-accent)]" checked={embedding === m.id} disabled={!m.ready || busy === "save"} onChange={() => setDraft({ ...draft, embedding: m.id })} />
              <span className="flex min-w-0 flex-col gap-0.5">
                <b>{m.name}</b>
                <span className="text-muted">{m.providerLabel} · {m.price ? `${money(m.price.in)} per 1M tokens` : "Free tier"}</span>
                <CheckResult model={m} />
                {m.privacy && <span className="text-[12px] text-muted">{m.privacy}</span>}
              </span>
            </label>
          ))}
          <label className={cn("flex min-w-0 flex-[1_1_260px] cursor-pointer items-start gap-3 rounded-lg border p-3.5 text-[13px] hover:bg-subtle", embedding === "off" ? "border-accent bg-accent/5" : "border-line")}>
            <input type="radio" name="embedding" className="mt-0.5 h-4 w-4 accent-[var(--color-accent)]" checked={embedding === "off"} disabled={busy === "save"} onChange={() => setDraft({ ...draft, embedding: "off" })} />
            <span className="flex min-w-0 flex-col gap-0.5">
              <b>Off</b>
              <span className="text-muted">Exact words only · Free</span>
              <span className="text-[12px] text-muted">"Doctor" won't find a note that says "GP".</span>
            </span>
          </label>
        </div>
        {failed.embedding && <div role="alert" className="break-words text-[12px] text-danger">{failed.embedding}</div>}
      </Card>

      <section aria-label="All models" className="overflow-x-auto rounded-xl border border-line bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
          <div>
            <CardTitle>All models</CardTitle>
            <p className="text-[13px] text-muted">Prices are for 1 million tokens (about 750,000 words): what the model reads / what it writes. AWS prices are for your region.</p>
          </div>
          <Button disabled={!!busy} onClick={() => void test()}>{busy === "test" ? <Spinner /> : <FlaskConical size={15} aria-hidden />}{busy === "test" ? "Testing…" : "Test models"}</Button>
        </div>
        <table className="w-full min-w-[760px] table-fixed border-separate border-spacing-0 text-[13px]">
          <thead>
            <tr className="text-left text-[12px] text-muted">
              <th scope="col" className={cn(head, "w-[24%] border-t pl-5")}>Model</th>
              <th scope="col" className={cn(head, "w-[16%] border-t")}>From</th>
              <th scope="col" className={cn(head, "w-[14%] border-t")}>Price</th>
              <th scope="col" className={cn(head, "w-[14%] border-t")}>Reads at once</th>
              <th scope="col" className={cn(head, "w-[32%] border-t")}>Last test</th>
            </tr>
          </thead>
          <tbody>
            {state.chat.map((m) => (
              <tr key={m.id} className="group align-top">
                <th scope="row" className={cn(cell, "pl-5 text-left font-medium")}>{m.name}</th>
                <td className={cn(cell, "text-muted")}>{m.providerLabel}</td>
                <td className={cn(cell, "whitespace-nowrap")}>{price(m)}</td>
                <td className={cn(cell, "text-muted")}>{size(m.context)} tokens</td>
                <td className={cell}><CheckResult model={m} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <CostsCard version={state} />

      {count > 0 && (
        <div className="sticky bottom-4 z-10 flex animate-rise flex-wrap items-center gap-x-5 gap-y-3 rounded-xl border border-line bg-surface px-5 py-3.5 shadow-lg" role="region" aria-label="Unsaved changes">
          <span className="text-[13px]" role="status">{busy === "save" ? "Saving. This can take up to a minute…" : <><b>{count === 1 ? "1 change" : `${count} changes`}</b> not saved yet</>}</span>
          <div className="flex gap-2">
            <Button disabled={busy === "save"} onClick={() => { setDraft(EMPTY); setFailed({}); }}>Discard</Button>
            <Button variant="primary" disabled={!!busy} onClick={() => void save()}>{busy === "save" && <Spinner />}Save</Button>
          </div>
        </div>
      )}
    </div>
  );
}
