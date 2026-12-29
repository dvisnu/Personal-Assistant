// The contract between the UI and its backend (web/server.py, next step).
// Shapes follow what the Python code already returns (plugins/file-ops/fs.py,
// plugins/knowledge-base/kb.py) and Hermes's Runs API events, simplified.

export type AgentId = "argus" | "research" | "knowledge" | "files" | "news" | "weather" | "drive" | "calendar" | "email" | "finance";

// ---------- Files (storage/) ----------

export type FileKind = "md" | "txt" | "docx" | "pdf" | "other";

export interface FileEntry {
  path: string; // relative to storage/, forward slashes: "samples/travel/passport.txt"
  name: string;
  type: "file" | "folder";
  kind: FileKind;
  size: number; // bytes (folders: number of items)
  modified: string; // ISO time
}

export interface FileContent {
  path: string;
  lines: string[]; // plain text (.docx/.pdf: extracted text)
  editable: boolean; // .md/.txt/.docx can be written; .pdf cannot
}

export interface TrashItem {
  id: string; // trash slot + path: "2026-12-17_091842/_spike/old-note.md"
  originalPath: string;
  type: "file" | "folder";
  reason: "deleted" | "replaced"; // replaced = previous version of an overwrite
  deletedAt: string;
  size: number;
}

export interface DeleteResult {
  deleted: string;
  trash: string;
}

// ---------- Knowledge search ----------

export type SearchMode = "hybrid" | "keyword" | "meaning";

export interface SearchHit {
  path: string;
  line: number; // first line of the passage
  endLine: number;
  text: string;
  matchedBy: "keyword" | "meaning" | "both";
  terms: string[]; // words that matched (keyword side)
  score: number;
  injectionWarning: boolean; // passage contains instructions aimed at AI assistants
}

export interface IndexStatus {
  documents: number;
  passages: number;
  fileTypes: string[];
  embeddings: string; // "Gemini Embedding 2, cached"
  meaning: boolean; // search by meaning is on
  lastIndexed: string | null;
}

// ---------- Google Drive connection ----------

export interface DriveStatus {
  /** setup = Google client not registered yet; ready = can sign in; waiting = the user is on
   *  Google's page; folders = signed in, creating the folders; connected = done. */
  state: "setup" | "ready" | "waiting" | "folders" | "connected";
  guardReady: boolean; // the guard that keeps Argus's terminal out of Drive is running
  error: string | null;
  url: string | null; // Google's sign-in page, while waiting
  clientPage: string;
  notice: string;
  foldersReady: boolean;
  folders: { name: string; purpose: string; root: boolean; url: string | null }[];
}

/** Google Calendar or Gmail. */
export interface CalendarStatus {
  /** checking = signed in, trying it once. The rest as for Drive: one Google sign-in for all of them. */
  state: "setup" | "ready" | "waiting" | "checking" | "connected";
  guardReady: boolean;
  error: string | null;
  url: string | null;
}

// ---------- Agents ----------

export interface AgentInfo {
  id: AgentId;
  name: string;
  subtitle: string;
  job: string;
  models: string[]; // first = main, rest = fallbacks in order
  tools: string[];
  soulPath: string;
  soul: string; // full SOUL.md text
}

export interface Guard {
  name: string;
  description: string;
  active: boolean;
}

// ---------- Planner ----------

/** What a to-do says, or what the plain words you type mean. */
export interface TodoFields {
  title: string;
  /** YYYY-MM-DD */
  date: string | null;
  /** HH:MM, or "" for no time. */
  time: string;
  /** Minutes before. null: no reminder. */
  remind: number | null;
  /** "", or a repeat (plugins/planner/dates.py). */
  rep: string;
  list: string;
  late: boolean;
  /** When it reminds you: YYYY-MM-DDTHH:MM. */
  remindAt: string | null;
  /** The repeat in words: "Every Monday". */
  repeats: string;
}
export interface Todo extends TodoFields { id: number; note: string; /** When you ticked it off. */ done: string | null }
export interface PlannerState { version: string; today: string; now: string; todos: Todo[]; done: Todo[]; doneTotal: number; lists: string[]; repeats: string[]; reach: Reach; jobs: Job[]; /** Why a job that is due can't start, or "". */ jobsWaiting: string }
/** From Google Calendar and the money notebook (web/backend/soon.py): the next 7 days. */
export interface Soon {
  items: { kind: "event" | "bill" | "income"; title: string; date: string; time: string; end?: string; /** Its last day, if it goes on for days. */ until?: string; where?: string; /** Another calendar's name. */ from?: string; amount?: string; late?: boolean }[];
  /** "" = read, "off" = not connected, otherwise why it couldn't be read. */
  calendar: string;
}
/** How reminders get to you. */
export interface Reach { pc: boolean; email: boolean; /** A Resend key is saved. */ resend: boolean; to: string; /** Emails waiting at Resend. */ waiting: number; /** Emails may wait at Resend; false: they go out at their time, with the PC on. */ ahead?: boolean; autostart: boolean; problems: { pc?: string; email?: string } }
/** Something Argus does by itself at its time (plugins/planner/jobs.py). */
export interface Job {
  id: number; title: string;
  /** What Argus works out each time, or "" for a finished email. */
  task: string; email: { to: string[]; cc: string[]; bcc: string[]; subject: string; body: string } | null;
  example: string; mayWords: string[];
  /** Everybody else it writes to. */
  outside: string[];
  tell: "full" | "short"; date: string; time: string; rep: string; repeats: string; next: string | null; state: "on" | "paused" | "done" | "deleted"; runs: JobRun[];
}
export interface JobRun {
  id: number; jobId: number; due: string; started: string | null; ended: string | null; text: string; problem: string; did: string[]; /** USD, estimated. */ cost: number | null;
  /** check: done, but it wanted more than you allowed. asks: it is late and waits for your answer. */
  state: "queued" | "running" | "done" | "check" | "failed" | "asks" | "missed" | "skipped";
}
export interface PlannerDone { change?: number | null; todos?: Todo[]; next?: Todo[]; deleted?: string[] }

// ---------- Finance ----------
// Every amount is a whole number of the smallest unit (paise, cents): 1250 = 12.50. See `decimals`.

export type EntryKind = "expense" | "income" | "transfer";

export interface MoneyEntry {
  id: number;
  kind: EntryKind;
  amount: number;
  /** What you paid in all, if others owe you a part of it. */
  paid: number | null;
  date: string; // YYYY-MM-DD
  category: string;
  what: string;
  /** The bill this paid. */
  billId?: number | null;
}

export interface CategorySpend {
  category: string;
  spent: number;
  limit: number | null;
  left: number | null;
  percent: number | null;
  /** In a normal month. null: no full month yet. */
  usual: number | null;
  /** What its bills cost more this month than their share per month: a bill every 2 months. `left` already counts it. */
  extra?: number;
  extraFor?: string[];
}

export interface DuePayment { bill: number; name: string; kind: "expense" | "income"; amount: number; category: string; every: string; due: string; days: number; /** The next one of this bill: the only one you can pay now. */ first: boolean; /** Entries that could be its payment, under another name. */ maybe?: { id: number; what: string; amount: number; date: string }[] }
export interface Bill { id: number; name: string; kind: "expense" | "income"; amount: number; category: string; every: string; due: string; perYear: number; lastPaid: string | null }
export interface Goal { id: number; name: string; target: number; saved: number; missing: number; by: string | null; percent: number; late: boolean;
  /** What you chose to put aside per month. null: there is a day instead, or no plan. */
  monthly: number | null;
  /** What it takes per month, from either. */
  perMonth: number | null;
  /** Put in this month so far, and what is still to do. */
  put: number;
  toPut: number;
  /** YYYY-MM you get there. */
  reached: string | null;
}
export interface DoneGoal { id: number; name: string; target: number; done: string }

/** Where a month's money is. comesIn = spent + bills + savings + left + spare, always. */
export interface Pots {
  comesIn: number;
  /** What it is based on. null: no income and no budget known yet. */
  from: "income" | "budget" | null;
  spent: number;
  bills: number;
  savings: number;
  left: number;
  /** Comes in, but isn't in the budget for the month: it has no job yet. */
  spare: number;
  /** If you go on like this. */
  leftAtEnd: number | null;
  /** In comesIn: left-over money you took into this month, and money taken out of goals. */
  fromBefore?: number;
  fromGoals?: number;
}

export interface BillStart { name: string; amount: number; category: string; due?: string }

/** What a button of the assistant does. */
export interface NoteAct {
  label: string;
  action?: string;
  body?: Record<string, unknown>;
  open?: "goal" | "bill" | "buy";
  id?: number;
  start?: BillStart;
  go?: "overview" | "plan" | "savings" | "activity";
  filter?: string;
  text?: string;
  suggest?: boolean;
}

export interface FinanceNote { id: string; title: string; text: string; rows: [string, number][]; act: NoteAct | null; tone: "bad" | "warn" | "info" | "good"; ai?: boolean }

export interface FinanceMessage {
  id: number;
  at?: string;
  /** What you wrote. Only this, or the rest. */
  me?: string;
  text?: string;
  answer?: string;
  error?: boolean;
  entries?: (MoneyEntry & { gone?: boolean })[];
  change?: number;
  offers?: NoteAct[];
  /** What it changed because you asked. */
  done?: { text: string; action: string; change: number | null; undone?: boolean }[];
  stopped?: boolean;
}

export interface FinanceProgress { busy: boolean; /** What it is doing. */ step?: string; looking: boolean; lookError: string | null; thread: FinanceMessage[] }

export interface FinanceAi extends FinanceProgress {
  notes: FinanceNote[];
  summary?: string;
  story: string;
  writtenByAi?: boolean;
  lookedAt?: string | null;
  lookDue?: boolean;
  unclear: { id: number; what: string; amount: number; date: string; guess: string[] }[];
}

export interface PlanSuggestion {
  income: number;
  incomeFrom: string;
  save: number;
  lines: { category: string; now: number; limit: number; usual: number | null; most: number | null; bills: number; type: "need" | "want"; why: string }[];
  limit: number;
  left: number | null;
  basedOn: string;
  notes: string[];
  by: "assistant" | "notebook";
}

export interface MoneyOverview {
  month: string; // YYYY-MM
  current: boolean;
  day: number;
  days: number;
  spent: number;
  income: number;
  setAside: number;
  left: number;
  categories: CategorySpend[];
  budget: { limit: number; spent: number; left: number; percent: number } | null;
  before: { month: string; spent: number; spentByNow: number } | null;
  forecast: number | null;
  /** What can still be spent after the bills to come and your goals. null: no income and no budget yet. */
  safe: { total: number; perDay: number; daysLeft: number; becauseOf: "income" | "budget"; billsToCome: number; forGoals: number; incomeToCome: number } | null;
  due: DuePayment[];
  biggest: { id: number; what: string; amount: number; date: string; category: string }[];
  goals: Goal[];
  plan: { income: number; save: number };
  pots: Pots;
  /** From earlier months, not in a goal yet. */
  leftover: { total: number; /** Earlier months used more than came in, by this much. */ short: number; /** From before the months below. */ had: number; used: number; since: string | null;
    months: { month: string; kept: number; /** Nobody wrote down what came in: the income of the plan counts. */ assumed: boolean }[] };
  /** Goals you bought. */
  finished: DoneGoal[];
  /** Bills of earlier months nobody wrote down. They aren't counted. */
  missed: { bill: number; name: string; kind: "expense" | "income"; amount: number; dates: string[] }[];
  /** Expected this month, but not written down yet. */
  incomeOpen?: number;
  incomeAssumed: boolean;
  people: { person: string; balance: number; last: string }[]; // balance > 0: they owe you
  alerts: { tone: "bad" | "warn" | "info"; text: string }[];
}

export interface FinanceState {
  /** null: Windows didn't say which one, so you pick it first. Then nothing else is here yet. */
  currency: string | null;
  decimals: number;
  now: string;
  today: string; // YYYY-MM-DD
  first: string; // the first month with something in it
  overview: MoneyOverview;
  entries: MoneyEntry[];
  bills: { bills: Bill[]; perYear: number; perMonth: number; maybe: { name: string; amount: number; category: string; times: number; last: string; perYear: number }[] };
  trends: { month: string; spent: number; income: number; setAside: number }[];
  /** Categories that are needs; the others are wants. */
  needs: string[];
  ai: FinanceAi;
  categories: { expense: string[]; income: string[] };
  every: string[];
}

export interface StatementLook {
  id: string;
  from: string;
  to: string;
  new: number;
  alreadyThere: number;
  skippedRows: number;
  assumed: string[];
  spent: number;
  income: number;
  ownAccounts: number;
  unplaced: { what: string; kind: EntryKind; times: number; amount: number }[];
  entries: (Omit<MoneyEntry, "id"> & { sure: boolean })[];
}

// ---------- Models ----------

export interface ModelInfo {
  id: string;
  name: string;
  provider: string;
  providerLabel: string;
  /** The same, where there is little room. */
  short: string;
  /** What to know before private text goes there. */
  privacy?: string | null;
  context?: number | null;
  /** USD per 1M tokens; none = a free tier. */
  price?: { in: number; out?: number } | null;
  /** Its provider has a key. */
  ready: boolean;
  check?: { ok: boolean; detail?: string | null; at: string } | null;
}

export interface AgentModels {
  id: AgentId;
  name: string;
  /** The model it uses, then its backups. Empty: none picked yet. */
  models: string[];
  readsYourFiles: boolean;
}

/** A company that runs models. One key each. */
export interface Provider {
  id: string;
  label: string;
  about: string;
  /** Where to get a key. */
  keyPage: string;
  connected: boolean;
}

export interface ModelsState {
  agents: AgentModels[];
  chat: ModelInfo[];
  embeddings: ModelInfo[];
  /** A model's id, "off" = exact words only, null = not decided yet. */
  embedding: string | null;
  maxModels: number;
  providers: Provider[];
  /** Where AWS runs its models. */
  region: string;
  regions: { id: string; name: string }[];
  /** Everything is picked and has a key: the rest of Argus works. */
  ready: boolean;
  /** After saving: who kept the old model, and why (agent id, or "embedding"). */
  errors?: Record<string, string>;
}

/** What AWS cost since the first recorded call, from the tokens AWS counted. */
export interface AwsCosts {
  total: number; // USD
  calls: number;
  /** Calls not in the total: AWS reported no tokens, or we have no price for the model. */
  unpriced: number;
  since: string | null;
  models: { model: string; name: string; calls: number; read: number; written: number; cost: number; unpriced: number }[];
}

export interface Skill {
  name: string;
  description: string;
}

export interface SystemStatus {
  mode: "live" | "demo";
  hermes: "connected" | "offline";
  model: string;
  /** false: models are still missing, so only the Models page works. */
  ready: boolean;
}

// ---------- Chat ----------

export interface Citation {
  path: string;
  line: number;
}

export interface FileReport {
  done: string[];
  notDone: string[];
  undo?: string;
}

export interface TraceStep {
  id: string;
  agent: AgentId;
  tool: string;
  preview: string;
  status: "running" | "done" | "error" | "waiting";
  durationMs?: number;
}

export interface Delegation {
  agent: Exclude<AgentId, "argus">;
  /** Asked at the same time as `agent` ("look everywhere"). */
  also?: Exclude<AgentId, "argus">[];
  steps: number;
  durationMs?: number;
  status: "running" | "waiting" | "done" | "failed";
}

export interface ApprovalRequest {
  id: string;
  agent: AgentId;
  action: "delete" | "overwrite" | "create" | "rename" | "move" | "rename and move" | "copy" | "edit" | "back up" | "restore" | "run" | "add" | "change" | "send" | "save as a draft" | "sort" | "add a rule" | "answer YES" | "answer NO" | "answer MAYBE" | "schedule" | "run now";
  path: string;
  detail: string;
  /** The full script or command for "run", or the full text of an email: what a yes would really start or send. */
  code?: string;
  /** What `code` is, if it needs saying: "Example, made just now". */
  codeLabel?: string;
  /** Something that can't be taken back: who Google will email. */
  warning?: string;
}

/** expired = nobody answered in time, or the run ended first: Hermes no longer waits for it. */
export type Approval = ApprovalRequest & { state: "pending" | "approved" | "denied" | "expired"; sending?: boolean };

export interface UserMessage {
  id: string;
  role: "user";
  text: string;
  at: string;
  /** The server never got it (Hermes offline...): replaced when you send again. */
  unsent?: boolean;
}

export interface AssistantMessage {
  id: string;
  role: "assistant";
  at: string;
  status: "thinking" | "streaming" | "done" | "error";
  text: string;
  delegation?: Delegation;
  citations?: Citation[];
  report?: FileReport;
  /** Every permission asked for during this answer, oldest first. */
  approvals?: Approval[];
  /** Why it failed. `text` keeps whatever had been written by then. */
  error?: string;
}

export type Message = UserMessage | AssistantMessage;

export interface ChatSummary {
  id: string;
  title: string;
  updated: string;
}

/** Events streamed while Argus works on one message (a "run"). */
export type RunEvent =
  | { type: "delegation.start"; agent: Delegation["agent"]; also?: Delegation["agent"][]; goal: string }
  | { type: "tool.started"; step: TraceStep }
  | { type: "tool.completed"; stepId: string; status: "done" | "error"; durationMs: number }
  | { type: "approval.request"; approval: ApprovalRequest }
  | { type: "approval.resolved"; approvalId: string; choice: "approved" | "denied" }
  | { type: "delegation.complete"; agent: Delegation["agent"]; also?: Delegation["agent"][]; steps: number; durationMs: number; ok: boolean }
  | { type: "message.delta"; text: string }
  | { type: "run.completed"; text: string; citations?: Citation[]; report?: FileReport }
  | { type: "run.failed"; error: string };

/** A chat's newest run and everything that happened in it so far (for a page that was reloaded). */
export interface LatestRun {
  runId: string;
  text: string;
  startedAt: string;
  done: boolean;
  events: RunEvent[];
}
