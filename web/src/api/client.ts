import type {
  AgentInfo, BudgetLine, ChatSummary, DeleteResult, DriveStatus, FileContent, FileEntry, FolderNode,
  Guard, IndexStatus, Message, RunEvent, SearchHit, SearchMode, Skill, SystemStatus, TrashItem,
} from "./types";

/** Everything the screens can ask for. Two implementations: live (our backend) and demo. */
export interface Api {
  status(): Promise<SystemStatus>;
  files: {
    tree(): Promise<FolderNode>;
    list(folder: string): Promise<FileEntry[]>;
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
    disconnect(): Promise<DriveStatus>;
  };
  agents: {
    list(): Promise<AgentInfo[]>;
    budget(): Promise<BudgetLine[]>;
    guards(): Promise<Guard[]>;
    skills(): Promise<Skill[]>;
  };
  chat: {
    list(): Promise<ChatSummary[]>;
    create(): Promise<ChatSummary>;
    history(chatId: string): Promise<Message[]>;
    /** Starts a run; events arrive through onEvent until run.completed / run.failed. */
    send(chatId: string, text: string, onEvent: (e: RunEvent) => void): Promise<{ runId: string; stop: () => void }>;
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
  const res = await fetch(url, init);
  const data = res.status === 204 ? undefined : await res.json().catch(() => undefined);
  if (!res.ok) throw new ApiError((data as { error?: string } | undefined)?.error ?? res.statusText, res.status);
  return data as T;
}

const q = (params: Record<string, string>) => new URLSearchParams(params).toString();

export const liveApi: Api = {
  status: () => call("GET", "/api/status"),
  files: {
    tree: () => call("GET", "/api/files/tree"),
    list: (folder) => call("GET", `/api/files/list?${q({ folder })}`),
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
  agents: {
    list: () => call("GET", "/api/agents"),
    budget: () => call("GET", "/api/budget"),
    guards: () => call("GET", "/api/guards"),
    skills: () => call("GET", "/api/skills"),
  },
  chat: {
    list: () => call("GET", "/api/chats"),
    create: () => call("POST", "/api/chats"),
    history: (chatId) => call("GET", `/api/chats/${encodeURIComponent(chatId)}/messages`),
    async send(chatId, text, onEvent) {
      const { runId } = await call<{ runId: string }>("POST", `/api/chats/${encodeURIComponent(chatId)}/messages`, { text });
      // Server-Sent Events: the server keeps this connection open and pushes one event per step.
      const source = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events`);
      source.onmessage = (m) => {
        const event = JSON.parse(m.data) as RunEvent;
        onEvent(event);
        if (event.type === "run.completed" || event.type === "run.failed") source.close();
      };
      source.onerror = () => {
        source.close();
        onEvent({ type: "run.failed", error: "Lost connection to the server." });
      };
      return { runId, stop: () => source.close() };
    },
    respond: (runId, approvalId, choice) =>
      call("POST", `/api/runs/${encodeURIComponent(runId)}/approval`, { approvalId, choice }),
  },
};

/** Use the live backend if it answers, otherwise the demo data. */
export async function connect(): Promise<Api> {
  if (import.meta.env.VITE_ARGUS_DEMO === "1") return (await import("./mock")).mockApi;
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1500);
    const res = await fetch("/api/status", { headers: HEADERS, signal: ctrl.signal });
    clearTimeout(timer);
    if (res.ok && (res.headers.get("content-type") ?? "").includes("json")) return liveApi;
  } catch {
    /* no backend running: fall through to demo */
  }
  return (await import("./mock")).mockApi;
}
