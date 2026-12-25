import type {
  AgentInfo, CalendarStatus, ChatSummary, DeleteResult, DriveStatus, FileContent, FileEntry, FinanceState, MoneyEntry, PlannerDone, PlannerState, Soon,
  AwsCosts, Guard, IndexStatus, LatestRun, Message, ModelsState, RunEvent, SearchHit, SearchMode, Skill, SystemStatus, TrashItem,
} from "./types";

/** Everything the screens can ask for. Two implementations: live (our backend) and demo. */
export interface Api {
  status(): Promise<SystemStatus>;
  files: {
    /** Every file and folder, a folder before what's in it. */
    all(): Promise<FileEntry[]>;
    read(path: string): Promise<FileContent>;
    write(path: string, content: string, mode: "create" | "overwrite"): Promise<{ path: string; previousVersion?: string }>;
    mkdir(path: string): Promise<{ path: string }>;
    move(source: string, destination: string): Promise<{ path: string }>;
    remove(path: string): Promise<DeleteResult>;
    upload(folder: string, files: File[]): Promise<FileEntry[]>;
    trash(): Promise<TrashItem[]>;
    restore(id: string): Promise<{ restored: string }>;
    erase(id: string): Promise<void>;
  };
  search: {
    query(q: string, mode: SearchMode): Promise<SearchHit[]>;
    status(): Promise<IndexStatus>;
    reindex(): Promise<IndexStatus>;
  };
  drive: {
    status(): Promise<DriveStatus>;
    /** One time: the client file downloaded from Google. */
    register(file: File): Promise<DriveStatus>;
    /** Starts the sign-in and returns Google's page to open. */
    connect(): Promise<{ url: string }>;
    cancel(): Promise<void>;
    makeFolders(): Promise<DriveStatus>;
    disconnect(): Promise<DriveStatus>; // Calendar and Gmail too: they share one sign-in
  };
  calendar: {
    status(): Promise<CalendarStatus>;
    connect(): Promise<{ url: string }>;
    cancel(): Promise<void>;
  };
  gmail: {
    status(): Promise<CalendarStatus>;
    connect(): Promise<{ url: string }>;
    cancel(): Promise<void>;
  };
  finance: {
    /** month: YYYY-MM, or "" for this month. */
    state(month: string): Promise<FinanceState>;
    /** In every month. */
    find(text: string): Promise<{ entries: MoneyEntry[]; count: number; spent: number; income: number }>;
    /** Every change, by name (web/backend/finance.py). Most answer with `change`, the number undo takes. */
    act<T = { change?: number }>(action: string, body: Record<string, unknown>): Promise<T>;
  };
  planner: {
    state(): Promise<PlannerState>;
    soon(): Promise<Soon>;
    /** Every change, by name (web/backend/planner.py). Most answer with `change`, the number undo takes. */
    act<T = PlannerDone>(action: string, body: Record<string, unknown>): Promise<T>;
  };
  agents: {
    list(): Promise<AgentInfo[]>;
    guards(): Promise<Guard[]>;
    skills(): Promise<Skill[]>;
  };
  models: {
    state(): Promise<ModelsState>;
    costs(): Promise<AwsCosts>;
    /** Agent id -> its model and backups. Only what changed. embedding: a model's id or "off". */
    save(agents: Record<string, string[]>, embedding?: string): Promise<ModelsState>;
    /** One tiny request to every model that has a key. */
    test(): Promise<ModelsState>;
    /** Checks the key, then stores it. An empty key keeps the stored one; region is for AWS only. */
    connect(provider: string, key: string, region?: string): Promise<ModelsState>;
    disconnect(provider: string): Promise<ModelsState>;
  };
  chat: {
    list(): Promise<ChatSummary[]>;
    create(): Promise<ChatSummary>;
    history(chatId: string): Promise<Message[]>;
    /** Starts a run. What happens in it arrives through follow(). */
    send(chatId: string, text: string): Promise<{ runId: string }>;
    /** Events of a run, from number `after` until run.completed / run.failed. Returns "stop listening". */
    follow(runId: string, after: number, onEvent: (e: RunEvent) => void): () => void;
    /** The chat's newest run, so a reloaded page can pick it up again. */
    latestRun(chatId: string): Promise<LatestRun | null>;
    /** Interrupts the run; it then ends with run.failed. */
    stop(runId: string): Promise<void>;
    respond(runId: string, approvalId: string, choice: "approved" | "denied"): Promise<void>;
  };
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

// ---------- live: talks to web/server.py through Vite's /api proxy ----------

// A custom header makes a browser on any OTHER site send a CORS preflight first, which our
// server refuses. So a random web page can't make your local server delete files.
const HEADERS = { "X-Argus-Client": "web" };

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: { ...HEADERS } };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  const res = await fetch(url, init).catch(() => { throw new ApiError("The Argus server isn't answering. Is web/server.py running?", 0); });
  const data = res.status === 204 ? undefined : await res.json().catch(() => undefined);
  if (!res.ok) throw new ApiError((data as { error?: string } | undefined)?.error ?? res.statusText, res.status);
  return data as T;
}

const RETRIES = 8; // with growing pauses: about half a minute of trying

/** Server-Sent Events: the server keeps this connection open and pushes one event per step. If it
 *  drops (laptop slept, server restarted), reconnect and ask only for the events not seen yet. */
function follow(runId: string, after: number, onEvent: (e: RunEvent) => void): () => void {
  let seen = after;
  let failures = 0;
  let source: EventSource;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const open = () => {
    let openedAt = Infinity;
    source = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events?after=${seen}`);
    source.onopen = () => { openedAt = Date.now(); };
    source.onmessage = (m) => {
      failures = 0;
      seen++;
      const event = JSON.parse(m.data) as RunEvent;
      if (event.type === "run.completed" || event.type === "run.failed") source.close();
      onEvent(event);
    };
    source.onerror = () => {
      source.close();
      if (Date.now() - openedAt > 5000) failures = 0; // it had worked for a while: a fresh drop
      if (failures++ < RETRIES) timer = setTimeout(open, Math.min(5000, 300 * 2 ** failures));
      else onEvent({ type: "run.failed", error: "Lost connection to the server." });
    };
  };
  open();
  return () => { clearTimeout(timer); source.close(); };
}

const q = (params: Record<string, string>) => new URLSearchParams(params).toString();

export const liveApi: Api = {
  status: () => call("GET", "/api/status"),
  files: {
    all: () => call("GET", "/api/files/all"),
    read: (path) => call("GET", `/api/files/read?${q({ path })}`),
    write: (path, content, mode) => call("POST", "/api/files/write", { path, content, mode }),
    mkdir: (path) => call("POST", "/api/files/mkdir", { path }),
    move: (source, destination) => call("POST", "/api/files/move", { source, destination }),
    remove: (path) => call("POST", "/api/files/delete", { path }),
    upload: (folder, files) => {
      const form = new FormData();
      form.append("folder", folder);
      files.forEach((f) => form.append("files", f));
      return call("POST", "/api/files/upload", form);
    },
    trash: () => call("GET", "/api/trash"),
    restore: (id) => call("POST", "/api/trash/restore", { id }),
    erase: (id) => call("POST", "/api/trash/erase", { id }),
  },
  search: {
    query: (query, mode) => call("GET", `/api/search?${q({ q: query, mode })}`),
    status: () => call("GET", "/api/search/status"),
    reindex: () => call("POST", "/api/search/reindex"),
  },
  drive: {
    status: () => call("GET", "/api/drive"),
    register: (file) => {
      const form = new FormData();
      form.append("file", file);
      return call("POST", "/api/drive/client", form);
    },
    connect: () => call("POST", "/api/drive/connect"),
    cancel: () => call("POST", "/api/drive/cancel"),
    makeFolders: () => call("POST", "/api/drive/folders"),
    disconnect: () => call("POST", "/api/drive/disconnect"),
  },
  calendar: {
    status: () => call("GET", "/api/calendar"),
    connect: () => call("POST", "/api/calendar/connect"),
    cancel: () => call("POST", "/api/calendar/cancel"),
  },
  gmail: {
    status: () => call("GET", "/api/gmail"),
    connect: () => call("POST", "/api/gmail/connect"),
    cancel: () => call("POST", "/api/gmail/cancel"),
  },
  finance: {
    state: (month) => call("GET", `/api/finance?${q({ month })}`),
    find: (text) => call("GET", `/api/finance/find?${q({ q: text })}`),
    act: (action, body) => call("POST", `/api/finance/${action}`, body),
  },
  planner: {
    state: () => call("GET", "/api/planner"),
    soon: () => call("GET", "/api/planner/soon"),
    act: (action, body) => call("POST", `/api/planner/${action}`, body),
  },
  agents: {
    list: () => call("GET", "/api/agents"),
    guards: () => call("GET", "/api/guards"),
    skills: () => call("GET", "/api/skills"),
  },
  models: {
    state: () => call("GET", "/api/models"),
    costs: () => call("GET", "/api/models/costs"),
    save: (agents, embedding) => call("POST", "/api/models", { agents, embedding }),
    test: () => call("POST", "/api/models/test"),
    connect: (provider, key, region) => call("POST", `/api/models/keys/${encodeURIComponent(provider)}`, { key, region }),
    disconnect: (provider) => call("POST", `/api/models/keys/${encodeURIComponent(provider)}/disconnect`),
  },
  chat: {
    list: () => call("GET", "/api/chats"),
    create: () => call("POST", "/api/chats"),
    history: (chatId) => call("GET", `/api/chats/${encodeURIComponent(chatId)}/messages`),
    send: (chatId, text) => call("POST", `/api/chats/${encodeURIComponent(chatId)}/messages`, { text }),
    follow,
    latestRun: (chatId) => call("GET", `/api/chats/${encodeURIComponent(chatId)}/run`),
    stop: (runId) => call("POST", `/api/runs/${encodeURIComponent(runId)}/stop`),
    respond: (runId, approvalId, choice) =>
      call("POST", `/api/runs/${encodeURIComponent(runId)}/approval`, { approvalId, choice }),
  },
};

/** Use the live backend if it answers, otherwise the demo data. */
export async function connect(): Promise<Api> {
  if (import.meta.env.VITE_ARGUS_DEMO === "1") return (await import("./mock")).mockApi;
  try {
    const ctrl = new AbortController();
    // Generous on purpose: the server needs about 2 s to notice that Hermes is off (Windows retries a
    // refused connection), and giving up earlier would show demo data next to a working server. With
    // no server at all the answer (a proxy error) comes right away.
    const timer = setTimeout(() => ctrl.abort(), 6000);
    const res = await fetch("/api/status", { headers: HEADERS, signal: ctrl.signal });
    clearTimeout(timer);
    if (res.ok && (res.headers.get("content-type") ?? "").includes("json")) return liveApi;
  } catch {
    /* no backend running: fall through to demo */
  }
  return (await import("./mock")).mockApi;
}
