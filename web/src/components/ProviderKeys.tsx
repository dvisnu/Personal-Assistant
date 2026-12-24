import { useEffect, useRef, useState } from "react";
import { ExternalLink, KeyRound } from "lucide-react";
import type { ModelsState, Provider } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { useKept } from "../lib/query";
import { Button, Card, CardTitle, Dialog, Field, inputClass, Spinner } from "./ui";

interface Props { state: ModelsState; onState: (s: ModelsState) => void }

export function ProviderKeys(props: Props) {
  return (
    <Card className="flex flex-col p-5" aria-label="Keys">
      <CardTitle>Keys</CardTitle>
      <p className="text-[13px] text-muted">Connect the companies whose models you want to use. One is enough. Keys are stored only on this PC.</p>
      <ul className="mt-2 flex flex-col">
        {props.state.providers.map((p) => <ProviderRow key={p.id} provider={p} {...props} />)}
      </ul>
    </Card>
  );
}

function ProviderRow({ provider: p, state, onState }: Props & { provider: Provider }) {
  const { api } = useApi();
  const toast = useToast();
  const aws = p.id === "bedrock"; // the only one with regions, and the only one that costs money
  const [key, setKey] = useState(""); // only here: a key has no business outliving this form
  const [region, setRegion] = useKept<string>("models.region", state.region);
  // Kept above the page, so a check that is running survives a look at another screen.
  const [editing, setEditing] = useKept(`models.${p.id}.editing`, false);
  const [busy, setBusy] = useKept<string | null>(`models.${p.id}.busy`, null);
  const [error, setError] = useKept<string | null>(`models.${p.id}.error`, null);
  const [confirming, setConfirming] = useState(false);
  // The form opens under its row, which may be at the edge of the screen; a problem makes it taller.
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => { if (editing) form.current?.scrollIntoView({ block: "nearest" }); }, [editing, error]);

  async function act(name: string, fn: () => Promise<ModelsState>, done: string) {
    setBusy(name);
    setError(null);
    try {
      const next = await fn();
      onState(next);
      setKey("");
      setEditing(false);
      const moved = Object.keys(next.errors ?? {});
      const down = name === "connect" && next.chat.filter((m) => m.provider === p.id).every((m) => m.check?.ok === false);
      if (moved.length) toast({ title: "Some agents kept their old region", body: moved.join(", "), tone: "error" });
      else toast(down ? { title: `${done}, but its model isn't answering`, body: "The key is saved. Try the model again later.", tone: "error" } : { title: done });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const problem = error && <div role="alert" className="break-words rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">{error}</div>;
  const keyId = `${p.id}-key`;
  return (
    <li className="flex flex-col gap-3 border-t border-line-soft py-3.5 first:border-0 last:pb-0" aria-label={p.label}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-[1_1_260px]">
          <div className="flex flex-wrap items-center gap-2">
            <b>{p.label}</b>
            <span role="status" className={cn("rounded-full px-2 py-0.5 text-[12px] font-medium", p.connected ? "bg-knowledge-tint text-knowledge" : "bg-ground text-muted")}>{p.connected ? "Connected" : "Not connected"}</span>
          </div>
          <p className="text-[13px] text-muted">{p.about}{aws && p.connected && <> Region: {state.regions.find((r) => r.id === state.region)?.name ?? state.region}.</>}</p>
        </div>
        {!editing && (p.connected ? <>
          <Button disabled={!!busy} aria-label={`Change ${p.label} key`} onClick={() => { setRegion(state.region); setError(null); setEditing(true); }}><KeyRound size={15} aria-hidden />{aws ? "Change key or region" : "Change key"}</Button>
          <Button variant="danger" disabled={!!busy} aria-label={`Remove ${p.label} key`} onClick={() => setConfirming(true)}>Remove key</Button>
        </> : <Button aria-label={`Connect ${p.label}`} onClick={() => { setError(null); setEditing(true); }}><KeyRound size={15} aria-hidden />Connect</Button>)}
      </div>

      {editing ? (
        <form ref={form} className="flex scroll-my-5 flex-col gap-3 rounded-lg border border-line-soft bg-subtle p-4" onSubmit={(e) => { e.preventDefault(); void act("connect", () => api.models.connect(p.id, key, aws ? region : undefined), `${p.label} is connected`); }}>
          <div className="flex flex-wrap gap-3">
            <div className="min-w-0 flex-[3_1_280px]">
              <Field id={keyId} label={`${p.label} API key`} hint={<><a className="inline-flex items-center gap-1 font-medium text-accent underline" href={p.keyPage} target="_blank" rel="noreferrer">Get a key<ExternalLink size={12} aria-hidden /></a>{p.connected && " Leave empty to check the key you have."}</>}>
                <input id={keyId} type="password" autoComplete="off" spellCheck={false} autoFocus className={inputClass} value={key} disabled={!!busy} onChange={(e) => setKey(e.target.value)} />
              </Field>
            </div>
            {aws && (
              <div className="min-w-0 flex-[2_1_200px]">
                <Field id="aws-region" label="Region" hint="Where AWS runs the models. All of these have every model.">
                  <select id="aws-region" className={cn(inputClass, "cursor-pointer")} value={region} disabled={!!busy} onChange={(e) => setRegion(e.target.value)}>
                    {state.regions.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                  </select>
                </Field>
              </div>
            )}
          </div>
          {problem}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" disabled={!!busy || (!p.connected && !key.trim())}>{busy === "connect" && <Spinner />}{busy === "connect" ? "Checking the key…" : p.connected ? "Check and save" : "Connect"}</Button>
            <Button disabled={!!busy} onClick={() => { setKey(""); setEditing(false); setError(null); }}>Cancel</Button>
            <span className="text-[12px] text-muted">{aws ? "Sends \"Say hi\" to each AWS model first. That costs far less than a cent." : "Sends \"Say hi\" to its model first, to check the key."}</span>
          </div>
        </form>
      ) : problem}

      <Dialog
        open={confirming} onClose={() => setConfirming(false)} title={`Remove the ${p.label} key?`}
        description={`The key is deleted from this PC. It keeps existing at ${p.label} until you delete it there too.`}
        footer={<>
          <Button onClick={() => setConfirming(false)}>Keep it</Button>
          <Button variant="danger" onClick={() => { setConfirming(false); void act("disconnect", () => api.models.disconnect(p.id), `${p.label} key removed`); }}>Remove key</Button>
        </>}
      />
    </li>
  );
}
