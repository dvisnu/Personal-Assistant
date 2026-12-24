// The real SOUL.md files from the repo, bundled as text (Vite's ?raw import).
// Demo mode shows these; the live backend reads them from disk instead.
import argus from "../../../agents/orchestrator/SOUL.md?raw";
import research from "../../../agents/research/SOUL.md?raw";
import knowledge from "../../../agents/knowledge/SOUL.md?raw";
import files from "../../../agents/files/SOUL.md?raw";
import news from "../../../agents/news/SOUL.md?raw";
import weather from "../../../agents/weather/SOUL.md?raw";
import drive from "../../../agents/drive/SOUL.md?raw";
import calendar from "../../../agents/calendar/SOUL.md?raw";
import email from "../../../agents/email/SOUL.md?raw";
import finance from "../../../agents/finance/SOUL.md?raw";

export const SOULS = { argus, research, knowledge, files, news, weather, drive, calendar, email, finance } as const;
