import { useCallback, useRef, useState } from "react";
import { CalendarDays, Check, ExternalLink, Folder, HardDrive, Mail, ShieldAlert, Upload, type LucideIcon } from "lucide-react";
import type { CalendarStatus, DriveStatus } from "../api/types";
import { useApi, useToast } from "../lib/context";
import { cn, errorText } from "../lib/format";
import { setQuery, useKept, usePoll, useQuery } from "../lib/query";
import { Button, Card, CardTitle, Dialog, LoadError, PageHeader, Skeleton, Spinner } from "../components/ui";

const PILL: Record<DriveStatus["state"] | CalendarStatus["state"], [string, string]> = {
  setup: ["Not connected", "bg-ground text-muted"],
  ready: ["Not connected", "bg-ground text-muted"],
  waiting: ["Waiting for you", "bg-warn-bg text-files"],
  folders: ["Creating folders", "bg-warn-bg text-files"],
  checking: ["Checking", "bg-warn-bg text-files"],
  connected: ["Connected", "bg-knowledge-tint text-knowledge"],
};

interface GoogleApp { app: "calendar" | "gmail"; name: string; icon: LucideIcon; agent: string; about: string; trying: string }

const CALENDAR: GoogleApp = {
  app: "calendar", name: "Google Calendar", icon: CalendarDays, agent: "Calendar", trying: "Trying your calendar…",
  about: "See your day, find free time, add and move events, invite people. Argus reads without asking, and asks before every change. The question names everyone who would get an email.",
};
const GMAIL: GoogleApp = {
  app: "gmail", name: "Gmail", icon: Mail, agent: "Email", trying: "Trying your inbox…",
  about: "Find and sum up emails, write and answer them, tidy your inbox. Argus reads without asking. Before an email goes out, you see every address and the full text. The emails it reads go to the AI model you picked for the email agent.",
};

export function ConnectionsPage() {
  return (
    <div className="flex flex-col gap-5 px-5 py-6 sm:px-7">
      <PageHeader title="Connections" description="Accounts Argus can work with. You sign in on the service's own page; Argus never sees your password." />
      <DriveCard />
      <GoogleCard {...CALENDAR} />
      <GoogleCard {...GMAIL} />
    </div>
  );
}

/** Opens Google's sign-in page in a new tab. `start` asks our backend for the link. */
async function openSignIn(start: () => Promise<{ url: string }>, tab: Window | null) {
  try {
    const { url } = await start();
    if (tab) tab.location.href = url;
  } catch (e) {
    tab?.close();
    throw e;
  }
}

/** Call this directly in the click: later, the browser would block the tab as a pop-up. */
function signInTab(): Window | null {
  const tab = window.open("about:blank", "_blank");
  if (tab) {
    tab.opener = null;
    tab.document.title = "Google sign-in";
    tab.document.body.textContent = "Opening Google's sign-in page. This can take up to a minute. Please keep this tab open…";
  }
  return tab;
}

function Waiting({ url }: { url: string | null }) {
  return (
    <div className="flex items-center gap-2.5 text-[13px]">
      <Spinner /><span>Finish signing in on the Google tab. This page updates by itself.
        {url && <> No tab? <a className="font-medium text-accent underline" href={url} target="_blank" rel="noreferrer">Open the sign-in page</a>.</>}</span>
    </div>
  );
}

function DriveCard() {
  const { api } = useApi();
  const toast = useToast();
  const { data: drive, error, reload: refresh } = useQuery("drive", () => api.drive.status());
  const { reload: reloadCalendar } = useQuery("calendar", () => api.calendar.status()); // one sign-in for all three
  const { reload: reloadGmail } = useQuery("gmail", () => api.gmail.status());
  const [busy, setBusy] = useKept<string | null>("drive.busy", null); // still busy when you come back to this page
  const [confirming, setConfirming] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const fail = useCallback((title: string, e: unknown) => toast({ title, body: errorText(e), tone: "error" }), [toast]);

  // While the user is on Google's page (or the folders are being made), ask how it's going.
  const working = drive?.state === "waiting" || drive?.state === "folders";
  usePoll(refresh, 1500, working);

  async function act(name: string, title: string, fn: () => Promise<DriveStatus | void>) {
    setBusy(name);
    try {
      const next = await fn();
      if (next) setQuery("drive", next); else await refresh();
    } catch (e) {
      fail(title, e);
      await refresh();
    } finally {
      if (name === "disconnect") await Promise.all([reloadCalendar(), reloadGmail()]);
      setBusy(null);
    }
  }

  function signIn() {
    const tab = signInTab();
    void act("connect", "Couldn't start the sign-in", () => openSignIn(api.drive.connect, tab));
  }

  if (!drive && error) return <Card className="max-w-3xl"><LoadError title="Couldn't check Google Drive" error={error} onRetry={() => void refresh()} /></Card>;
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

      {drive.state === "waiting" && <Waiting url={drive.url} />}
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
        description="Argus loses access until you connect again. Google Calendar and Gmail use the same sign-in, so they disconnect too. Your files and folders in Drive stay as they are."
        footer={<>
          <Button onClick={() => setConfirming(false)}>Keep connected</Button>
          <Button variant="danger" onClick={() => { setConfirming(false); void act("disconnect", "Couldn't disconnect", () => api.drive.disconnect()); }}>Disconnect all</Button>
        </>}
      />
    </Card>
  );
}

function GoogleCard({ app, name: title, icon: Icon, agent, about, trying }: GoogleApp) {
  const { api } = useApi();
  const toast = useToast();
  const { data: status, error, reload: refresh } = useQuery(app, () => api[app].status());
  const others = app === "calendar" ? "Google Drive and Gmail" : "Google Drive and Calendar";
  const { reload: reloadOther } = useQuery(app === "calendar" ? "gmail" : "calendar", () => api[app === "calendar" ? "gmail" : "calendar"].status());
  const [busy, setBusy] = useKept<string | null>(`${app}.busy`, null);
  const [confirming, setConfirming] = useState(false);

  usePoll(refresh, 1500, status?.state === "waiting" || status?.state === "checking");

  async function act(name: string, problem: string, fn: () => Promise<unknown>) {
    setBusy(name);
    try {
      await fn();
    } catch (e) {
      toast({ title: problem, body: errorText(e), tone: "error" });
    } finally {
      await refresh();
      if (name === "disconnect") await reloadOther();
      setBusy(null);
    }
  }

  if (!status && error) return <Card className="max-w-3xl"><LoadError title={`Couldn't check ${title}`} error={error} onRetry={() => void refresh()} /></Card>;
  if (!status) return <Card className="max-w-3xl p-5"><Skeleton className="h-24" /></Card>;
  const [pill, pillStyle] = PILL[status.state];
  const connected = status.state === "connected";

  return (
    <Card className="flex max-w-3xl flex-col gap-4 p-5" aria-label={title}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-ground text-body"><Icon size={22} aria-hidden /></span>
        <div className="min-w-0 flex-[1_1_220px]">
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle>{title}</CardTitle>
            <span role="status" className={cn("rounded-full px-2 py-0.5 text-[12px] font-medium", pillStyle)}>{pill}</span>
          </div>
          <p className="text-[13px] text-muted">{about}</p>
        </div>
        {status.state === "ready" && (
          <Button variant="primary" size="lg" disabled={!!busy || !status.guardReady} onClick={() => {
            const tab = signInTab();
            void act("connect", "Couldn't start the sign-in", () => openSignIn(api[app].connect, tab));
          }}>
            {busy === "connect" && <Spinner />}Connect {title}
          </Button>
        )}
        {status.state === "waiting" && <Button disabled={!!busy} onClick={() => void act("cancel", "Couldn't cancel", () => api[app].cancel())}>Cancel</Button>}
        {connected && <Button variant="danger" disabled={!!busy} onClick={() => setConfirming(true)}>Disconnect</Button>}
      </div>

      {status.error && <div role="alert" className="break-words rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">{status.error}</div>}
      {!status.guardReady && (
        <div className="flex gap-2.5 rounded-lg border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px]">
          <ShieldAlert size={18} className="mt-0.5 shrink-0 text-files" aria-hidden />
          <span>{connected
            ? `The ${agent} safety guard isn't running, so changes could happen without asking. Restart Hermes, or disconnect.`
            : `Sign-in is locked until the ${agent} agent is running in Hermes. Run scripts/deploy.py, then restart Hermes.`}</span>
        </div>
      )}
      {status.state === "setup" && <p className="text-[13px] text-muted">First do the one-time setup under Google Drive above. It counts for all of them.</p>}
      {status.state === "ready" && <p className="text-[13px] text-muted">Google asks you to sign in again and lists what Argus may do. Tick every box, also the ones for apps you connected before: they all share one sign-in.</p>}
      {status.state === "waiting" && <Waiting url={status.url} />}
      {status.state === "checking" && <div className="flex items-center gap-2.5 text-[13px]"><Spinner />Signed in. {trying}</div>}

      <Dialog
        open={confirming} onClose={() => setConfirming(false)} title={`Disconnect ${title}?`}
        description={`${others} use the same sign-in, so they disconnect too. You can connect each one again afterwards. Nothing in your Google account is deleted.`}
        footer={<>
          <Button onClick={() => setConfirming(false)}>Keep connected</Button>
          <Button variant="danger" onClick={() => { setConfirming(false); void act("disconnect", "Couldn't disconnect", async () => setQuery("drive", await api.drive.disconnect())); }}>Disconnect all</Button>
        </>}
      />
    </Card>
  );
}
