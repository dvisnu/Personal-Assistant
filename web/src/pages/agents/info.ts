import type { AgentId } from "../../api/types";

/** The team, grouped by what it can touch. */
export const LANES: { title: string; about: string; agents: AgentId[] }[] = [
  { title: "On the web", about: "Facts, headlines and forecasts", agents: ["research", "news", "weather"] },
  { title: "On this PC", about: "Your documents in storage/", agents: ["knowledge", "files"] },
  { title: "In your Google account", about: "Your Drive, calendar and inbox", agents: ["drive", "calendar", "email"] },
];

/** These read private text, so they stay away from Google's free models. */
export const READS_YOUR_FILES: AgentId[] = ["knowledge", "files", "drive", "calendar", "email"];

/** Each tool in plain words. asks: it waits for your yes. A tool that isn't here is shown by its code name only. */
export const TOOLS: Record<string, { does: string; asks?: true }> = {
  delegate_task: { does: "Hands a job to a specialist" },
  memory: { does: "Remembers what you tell it" },
  skills: { does: "Uses saved how-tos, such as explain-tutor" },
  web: { does: "Looks something up quickly" },
  terminal: { does: "Runs commands; risky ones ask", asks: true },
  web_search: { does: "Searches the web" },
  web_extract: { does: "Reads a web page" },
  kb_list: { does: "Lists your documents" },
  kb_search: { does: "Searches by words and meaning" },
  kb_read: { does: "Reads a document" },
  fs_list: { does: "Lists folders and files" },
  fs_read: { does: "Reads a file" },
  fs_mkdir: { does: "Makes a folder" },
  fs_move: { does: "Moves or renames" },
  fs_write: { does: "Creates and adds to files; replacing one asks", asks: true },
  fs_delete: { does: "Moves to the trash", asks: true },
  news_headlines: { does: "Collects headlines" },
  weather_forecast: { does: "Gets the forecast" },
  drive_search: { does: "Searches your Drive" },
  drive_read: { does: "Reads a file" },
  drive_report: { does: "Reports what could be cleaned up" },
  drive_create: { does: "Saves a new file", asks: true },
  drive_create_folder: { does: "Makes a folder", asks: true },
  drive_trash: { does: "Moves to Drive's trash", asks: true },
  drive_restore: { does: "Restores from the trash", asks: true },
  drive_move: { does: "Moves or renames", asks: true },
  drive_copy: { does: "Copies a file", asks: true },
  drive_edit_doc: { does: "Edits a Doc", asks: true },
  drive_edit_sheet: { does: "Edits a Sheet", asks: true },
  drive_backup: { does: "Backs up storage/", asks: true },
  calendar_events: { does: "Reads your events" },
  calendar_free: { does: "Finds free time" },
  calendar_add: { does: "Adds an event", asks: true },
  calendar_change: { does: "Moves or changes one", asks: true },
  calendar_delete: { does: "Cancels an event", asks: true },
  calendar_reply: { does: "Answers an invitation", asks: true },
  mail_search: { does: "Finds emails" },
  mail_read: { does: "Reads an email" },
  mail_waiting: { does: "Shows who hasn't replied" },
  mail_list: { does: "Lists labels, rules and drafts" },
  mail_send: { does: "Sends, replies, forwards", asks: true },
  mail_draft: { does: "Saves a draft", asks: true },
  mail_sort: { does: "Archives, labels, deletes", asks: true },
  mail_rule: { does: "Makes an inbox rule", asks: true },
};

export const TRY: Record<AgentId, string[]> = {
  argus: ["Plan my day", "What did I save about Japan, and what's the weather there?"],
  research: ["What's the latest Hermes Agent release?", "Compare the two newest e-readers"],
  knowledge: ["When does my passport expire?", "Which medicines do I react to?"],
  files: ["Add milk to my shopping list", "Turn my Japan notes into a packing list"],
  news: ["What's new in AI today?", "Headlines about cricket this week"],
  weather: ["Do I need an umbrella in Leeds tomorrow?", "Will it rain in Kyoto on Saturday?"],
  drive: ["What could I clean up in my Drive?", "Back up storage/ to Drive"],
  calendar: ["What's on this week?", "When am I free on Friday afternoon?"],
  email: ["What needs a reply?", "Who hasn't answered me yet?"],
};
