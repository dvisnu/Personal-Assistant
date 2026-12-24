import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import "@fontsource-variable/inter";
import "@fontsource/space-grotesk/500.css";
import "@fontsource/space-grotesk/600.css";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/500.css";
import "./index.css";
import { ApiProvider, ToastProvider } from "./lib/context";
import { Logo, Page, Shell } from "./components/Shell";
import { ChatIndex, ChatPage } from "./chat/ChatPage";
import { FilesPage } from "./pages/FilesPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { AgentsPage } from "./pages/AgentsPage";
import { ConnectionsPage } from "./pages/ConnectionsPage";
import { ModelsPage } from "./pages/ModelsPage";

const router = createBrowserRouter([
  {
    element: <Shell />,
    children: [
      { index: true, element: <Navigate to="/chat" replace /> },
      { path: "chat", element: <ChatIndex /> },
      { path: "chat/:chatId", element: <ChatPage /> },
      {
        element: <Page />,
        children: [
          { path: "files", element: <FilesPage /> },
          { path: "knowledge", element: <KnowledgePage /> },
          { path: "agents", element: <AgentsPage /> },
          { path: "models", element: <ModelsPage /> },
          { path: "connections", element: <ConnectionsPage /> },
        ],
      },
      { path: "*", element: <Navigate to="/chat" replace /> },
    ],
  },
]);

const Loading = (
  <div className="grid h-full place-items-center text-muted">
    <div className="flex items-center gap-2.5"><Logo className="h-6 w-6 animate-pulse-dot" />Connecting…</div>
  </div>
);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider>
      <ApiProvider fallback={Loading}>
        <RouterProvider router={router} />
      </ApiProvider>
    </ToastProvider>
  </StrictMode>,
);
