import { useState } from "react";
import { AlertTriangle, Check, ChevronDown, Cloud, ExternalLink, FlaskConical, KeyRound } from "lucide-react";
import type { AgentId, AgentModels, ModelInfo, ModelsState } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText, formatAgo, formatWhen } from "../lib/format";
import { setQuery, useKept, usePoll, useQuery } from "../lib/query";
import { AGENT_DOT, AGENT_TEXT, Button, Card, CardTitle, Dialog, Field, inputClass, LoadError, PageHeader, Skeleton, Spinner } from "../components/ui";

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

function ModelSelect({ label, value, models, optional, custom, disabled, onChange }: {
  label: string; value: string; models: ModelInfo[]; optional?: boolean; custom?: string | null; disabled?: boolean; onChange: (id: string) => void;
}) {
  const groups = [...new Set(models.map((m) => m.providerLabel))];
  return (
    <div className="relative">
      <select
        aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}
        className={cn(inputClass, "cursor-pointer appearance-none truncate pr-8 text-[13px] disabled:cursor-not-allowed disabled:opacity-60", !value && "text-muted")}
      >
        {optional ? <option value="">None</option> : !value && <option value="" disabled>{custom ? `Set outside this page: ${custom}` : "Pick a model"}</option>}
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

function AwsCard({ state, onState }: { state: ModelsState; onState: (s: ModelsState) => void }) {
  const { api } = useApi();
  const toast = useToast();
  const { connected, region: current, regions } = state.aws;
  const [key, setKey] = useState(""); // only here: a key has no business outliving this form
  const [region, setRegion] = useKept<string>("models.region", current);
  const [editing, setEditing] = useKept("models.awsEditing", false);
  const [busy, setBusy] = useKept<string | null>("models.awsBusy", null);
  const [error, setError] = useKept<string | null>("models.awsError", null);
  const [confirming, setConfirming] = useState(false);
  const open = !connected || editing;

  async function act(name: string, fn: () => Promise<ModelsState>, done: string) {
    setBusy(name);
    setError(null);
    try {
      const next = await fn();
      onState(next);
      setKey("");
      setEditing(false);
      const failed = Object.keys(next.errors ?? {});
      toast(failed.length ? { title: "Some agents kept their old region", body: failed.join(", "), tone: "error" } : { title: done });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="flex flex-col gap-4 p-5" aria-label="AWS Bedrock">
      <div className="flex flex-wrap items-center gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-ground text-body"><Cloud size={22} aria-hidden /></span>
        <div className="min-w-0 flex-[1_1_260px]">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>AWS Bedrock</CardTitle>
            <span role="status" className={cn("rounded-full px-2 py-0.5 text-[12px] font-medium", connected ? "bg-knowledge-tint text-knowledge" : "bg-ground text-muted")}>{connected ? "Connected" : "Not connected"}</span>
          </div>
          <p className="text-[13px] text-muted">
            {connected ? <>Region: {regions.find((r) => r.id === current)?.name ?? current}. AWS bills you for what the agents use.</>
              : <>One key for the eight AWS chat models and Cohere's embeddings. Paid: AWS bills you for what the agents use.</>}
          </p>
        </div>
        {connected && !editing && <>
          <Button disabled={!!busy} onClick={() => { setRegion(current); setError(null); setEditing(true); }}><KeyRound size={15} aria-hidden />Change key or region</Button>
          <Button variant="danger" disabled={!!busy} onClick={() => setConfirming(true)}>Remove key</Button>
        </>}
      </div>

      {open && (
        <form className="flex flex-col gap-3 rounded-lg border border-line-soft bg-subtle p-4" onSubmit={(e) => { e.preventDefault(); void act("connect", () => api.models.connectAws(key, region), "AWS Bedrock is connected"); }}>
          <div className="flex flex-wrap gap-3">
            <div className="min-w-0 flex-[3_1_280px]">
              <Field id="aws-key" label="Bedrock API key" hint={connected ? "Leave empty to keep the key you have." : <>Get one from <a className="inline-flex items-center gap-1 font-medium text-accent underline" href="https://console.aws.amazon.com/bedrock/home#/api-keys" target="_blank" rel="noreferrer">AWS, under API keys<ExternalLink size={12} aria-hidden /></a>. It's stored only on this PC, with your other keys.</>}>
                <input id="aws-key" type="password" autoComplete="off" spellCheck={false} className={inputClass} value={key} disabled={!!busy} onChange={(e) => setKey(e.target.value)} />
              </Field>
            </div>
            <div className="min-w-0 flex-[2_1_200px]">
              <Field id="aws-region" label="Region" hint="Where AWS runs the models. All of these have every model.">
                <select id="aws-region" className={cn(inputClass, "cursor-pointer")} value={region} disabled={!!busy} onChange={(e) => setRegion(e.target.value)}>
                  {regions.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                </select>
              </Field>
            </div>
          </div>
          {error && <div role="alert" className="break-words rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">{error}</div>}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" disabled={!!busy || (!connected && !key.trim())}>{busy === "connect" && <Spinner />}{busy === "connect" ? "Checking every model…" : connected ? "Check and save" : "Connect"}</Button>
            {connected && <Button disabled={!!busy} onClick={() => { setKey(""); setEditing(false); setError(null); }}>Cancel</Button>}
            <span className="text-[12px] text-muted">Sends "Say hi" to each AWS model first. That costs far less than a cent.</span>
          </div>
        </form>
      )}
      {!open && error && <div role="alert" className="break-words rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">{error}</div>}

      <Dialog
        open={confirming} onClose={() => setConfirming(false)} title="Remove the AWS key?"
        description="The key is deleted from this PC. It keeps existing at AWS until you delete it there too."
        footer={<>
          <Button onClick={() => setConfirming(false)}>Keep it</Button>
          <Button variant="danger" onClick={() => { setConfirming(false); void act("disconnect", () => api.models.disconnectAws(), "AWS key removed"); }}>Remove key</Button>
        </>}
      />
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
  const { api } = useApi();
  const toast = useToast();
  const { data: state, error, reload } = useQuery("models", () => api.models.state());
  // Kept above the page: half-made choices and a running save survive a look at another screen.
  const [draft, setDraft] = useKept<Draft>("models.draft", EMPTY);
  const [busy, setBusy] = useKept<"save" | "test" | null>("models.busy", null);
  const [failed, setFailed] = useKept<Record<string, string>>("models.failed", {});

  if (error && !state) return <LoadError title="Couldn't load the models" error={error} onRetry={() => void reload()} />;
  if (!state) return <div className="flex flex-col gap-5 px-5 py-6 sm:px-7"><PageHeader title="Models" /><Skeleton className="h-28" /><Skeleton className="h-96" /></div>;

  const max = state.maxModels;
  const onState = (s: ModelsState) => setQuery("models", s);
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
      toast(n ? { title: n === 1 ? "One change wasn't saved" : `${n} changes weren't saved`, body: Object.values(errors)[0], tone: "error" } : { title: "Saved", body: "Used from your next message." });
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

      <AwsCard state={state} onState={onState} />

      <section aria-label="Model per agent" className="overflow-x-auto rounded-xl border border-line bg-surface">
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
                        label={`${a.name}: ${SLOTS[i].toLowerCase()}`} value={id} models={state.chat} optional={i > 0} custom={a.custom}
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
          <p className="text-[13px] text-muted">The embedding model turns your documents into numbers, so the knowledge agent can find text that means the same. After a change, all your documents are sent to the new one once.</p>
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
          <span className="text-[13px]" role="status">{busy === "save" ? "Saving. This takes a few seconds…" : <><b>{count === 1 ? "1 change" : `${count} changes`}</b> not saved yet</>}</span>
          <div className="flex gap-2">
            <Button disabled={busy === "save"} onClick={() => { setDraft(EMPTY); setFailed({}); }}>Discard</Button>
            <Button variant="primary" disabled={!!busy} onClick={() => void save()}>{busy === "save" && <Spinner />}Save</Button>
          </div>
        </div>
      )}
    </div>
  );
}
