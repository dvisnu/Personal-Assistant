import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ExternalLink, Folder, HardDrive, ShieldAlert, Upload } from "lucide-react";
import type { DriveStatus } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn } from "../lib/format";
import { Button, Card, CardTitle, Dialog, PageHeader, Skeleton, Spinner } from "../components/ui";

const PILL: Record<DriveStatus["state"], [string, string]> = {
  setup: ["Not connected", "bg-ground text-muted"],
  ready: ["Not connected", "bg-ground text-muted"],
  waiting: ["Waiting for you", "bg-warn-bg text-files"],
  folders: ["Creating folders", "bg-warn-bg text-files"],
  connected: ["Connected", "bg-knowledge-tint text-knowledge"],
};

export function ConnectionsPage() {
  return (
    <div className="flex flex-col gap-5 px-5 py-6 sm:px-7">
      <PageHeader title="Connections" description="Accounts Argus can work with. You sign in on the service's own page; Argus never sees your password." />
      <DriveCard />
    </div>
  );
}

function DriveCard() {
  const { api } = useApi();
  const toast = useToast();
  const [drive, setDrive] = useState<DriveStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const fail = useCallback((title: string, e: unknown) => toast({ title, body: e instanceof Error ? e.message : String(e), tone: "error" }), [toast]);
  const refresh = useCallback(() => api.drive.status().then(setDrive).catch((e) => fail("Couldn't check Google Drive", e)), [api, fail]);
  useEffect(() => { void refresh(); }, [refresh]);

  // While the user is on Google's page (or the folders are being made), ask how it's going.
  const working = drive?.state === "waiting" || drive?.state === "folders";
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => void refresh(), 1500);
    return () => clearInterval(timer);
  }, [working, refresh]);

  async function act(name: string, title: string, fn: () => Promise<DriveStatus | void>) {
    setBusy(name);
    try {
      const next = await fn();
      if (next) setDrive(next); else await refresh();
    } catch (e) {
      fail(title, e);
      await refresh();
    } finally {
      setBusy(null);
    }
  }

  function signIn() {
    // Open the tab now, while the browser still counts this as a click (later = blocked pop-up).
    const tab = window.open("about:blank", "_blank");
    if (tab) {
      tab.opener = null;
      tab.document.title = "Google sign-in";
      tab.document.body.textContent = "Opening Google's sign-in page. This can take a few seconds…";
    }
    void act("connect", "Couldn't start the sign-in", async () => {
      try {
        const { url } = await api.drive.connect();
        if (tab) tab.location.href = url;
      } catch (e) {
        tab?.close();
        throw e;
      }
    });
  }

  if (!drive) return <Card className="max-w-3xl p-5"><Skeleton className="h-24" /></Card>;
  const [pill, pillStyle] = PILL[drive.state];
  const connected = drive.state === "connected";

  return (
    <Card className="flex max-w-3xl flex-col gap-4 p-5" aria-label="Google Drive">
      <div className="flex flex-wrap items-center gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-ground text-body"><HardDrive size={22} aria-hidden /></span>
        <div className="min-w-0 flex-[1_1_220px]">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>Google Drive</CardTitle>
            <span role="status" className={cn("rounded-full px-2 py-0.5 text-[12px] font-medium", pillStyle)}>{pill}</span>
          </div>
          <p className="text-[13px] text-muted">Find and read your files, and save, edit or organise them. Argus reads without asking, and asks before every change.</p>
        </div>
        {drive.state === "ready" && (
          <Button variant="primary" size="lg" disabled={!!busy || !drive.guardReady} onClick={signIn}>
            {busy === "connect" && <Spinner />}Connect Google Drive
          </Button>
        )}
        {drive.state === "waiting" && <Button disabled={!!busy} onClick={() => void act("cancel", "Couldn't cancel", () => api.drive.cancel())}>Cancel</Button>}
        {connected && <Button variant="danger" disabled={!!busy} onClick={() => setConfirming(true)}>Disconnect</Button>}
      </div>

      {drive.error && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">
          <span className="min-w-0 flex-1 break-words">{drive.error}</span>
        </div>
      )}
      {!drive.guardReady && (
        <div className="flex gap-2.5 rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">
          <ShieldAlert size={18} className="mt-0.5 shrink-0 text-files" aria-hidden />
          <span>{connected
            ? "The Drive safety guard isn't running, so Argus's terminal could change your Drive without asking. Restart Hermes, or disconnect."
            : "Sign-in is locked until the Drive safety guard is running. Run scripts/deploy.py, then restart Hermes."}</span>
        </div>
      )}

      {drive.state === "setup" && (
        <div className="flex flex-col gap-3 rounded-lg border border-line-soft bg-subtle p-4 text-[13px]">
          <div><b>One-time setup.</b> <span className="text-muted">Google asks every app to register once. After this, connecting is one button.</span></div>
          <ol className="flex list-decimal flex-col gap-2.5 pl-5">
            <li>
              Open Google's page, click <b>Create Client</b> and download the file.
              <div className="mt-1.5">
                <a href={drive.clientPage} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center gap-2 rounded-lg border border-control bg-surface px-3.5 font-medium hover:bg-ground">
                  <ExternalLink size={15} aria-hidden />Open Google's page
                </a>
              </div>
            </li>
            <li>
              Choose that file here. Argus installs Google's Drive tool and sets it up.
              <div className="mt-1.5">
                <input
                  ref={picker} type="file" accept=".json,application/json" className="hidden" aria-label="Google client file"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = ""; // picking the same file again must fire again
                    if (file) void act("register", "That file didn't work", () => api.drive.register(file));
                  }}
                />
                <Button variant="dark" disabled={!!busy} onClick={() => picker.current?.click()}>
                  {busy === "register" ? <Spinner /> : <Upload size={15} aria-hidden />}{busy === "register" ? "Setting up…" : "Choose file"}
                </Button>
              </div>
            </li>
          </ol>
        </div>
      )}

      {drive.state === "waiting" && (
        <div className="flex items-center gap-2.5 text-[13px]">
          <Spinner /><span>Finish signing in on the Google tab. This page updates by itself.
            {drive.url && <> No tab? <a className="font-medium text-accent underline" href={drive.url} target="_blank" rel="noreferrer">Open the sign-in page</a>.</>}</span>
        </div>
      )}
      {drive.state === "folders" && <div className="flex items-center gap-2.5 text-[13px]"><Spinner />Signed in. Creating your Argus folders…</div>}

      <div className="flex flex-col gap-2 border-t border-line-soft pt-4">
        <h3 className="text-[13px] font-semibold">{connected ? "Folders in your Drive" : "Connecting creates these folders in your Drive"}</h3>
        <ul className="flex flex-col gap-1.5 text-[13px]">
          {drive.folders.map((f) => (
            <li key={f.name} className={cn("flex flex-wrap items-center gap-x-2", !f.root && "pl-6")}>
              <span className="inline-flex items-center gap-1.5 font-medium">
                {f.url ? <Check size={14} className="text-knowledge-solid" aria-label="created" /> : <Folder size={14} className="text-faint" aria-hidden />}
                {f.url ? <a href={f.url} target="_blank" rel="noreferrer" className="underline decoration-control underline-offset-2 hover:decoration-current">{f.name}</a> : f.name}
              </span>
              <span className="text-muted">{f.purpose}</span>
            </li>
          ))}
        </ul>
        {connected && !drive.foldersReady && (
          <div><Button variant="dark" disabled={!!busy} onClick={() => void act("folders", "Couldn't create the folders", () => api.drive.makeFolders())}>{busy === "folders" && <Spinner />}Create missing folders</Button></div>
        )}
        {drive.notice && <p className="text-[12px] text-muted">{drive.notice}</p>}
      </div>

      <Dialog
        open={confirming} onClose={() => setConfirming(false)} title="Disconnect Google Drive?"
        description="Argus loses access until you connect again. Your files and folders in Drive stay as they are."
        footer={<>
          <Button onClick={() => setConfirming(false)}>Keep connected</Button>
          <Button variant="danger" onClick={() => { setConfirming(false); void act("disconnect", "Couldn't disconnect", () => api.drive.disconnect()); }}>Disconnect</Button>
        </>}
      />
    </Card>
  );
}
