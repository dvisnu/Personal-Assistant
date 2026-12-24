import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The UI runs on Vite's dev server. Calls to /api go to our backend (web/server.py, next step).
// Until that exists the app uses its built-in demo data (src/api/mock.ts).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Browsers that know light-dark() themselves (all since 2024): the CSS stays as written.
  build: { cssTarget: ["chrome123", "edge123", "firefox120", "safari17.5"] },
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765" },
    // SOUL.md files live outside web/ (src/api/souls.ts imports them)
    fs: { allow: [".."] },
  },
});
