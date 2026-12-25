import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import { MotionConfig } from "motion/react";
import "@fontsource-variable/schibsted-grotesk";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/500.css";
import "./index.css";
import { ApiProvider, ToastProvider } from "./lib/context";
import { Logo } from "./components/Logo";
import { Page, Shell } from "./components/Shell";
import { ChatIndex, ChatPage } from "./chat/ChatPage";
import { FilesPage } from "./pages/FilesPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { FinancePage } from "./pages/FinancePage";
import { PlannerPage } from "./pages/PlannerPage";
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
      { path: "files", element: <FilesPage /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "finance", element: <FinancePage /> },
      { path: "planner", element: <PlannerPage /> },
      {
        element: <Page />,
        children: [
          { path: "knowledge", element: <KnowledgePage /> },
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
    <div className="flex items-center gap-2.5"><Logo kind="working" className="h-8 w-8" />Connecting…</div>
  </div>
);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* user: springs follow the "reduce motion" setting of Windows */}
    <MotionConfig reducedMotion="user">
      <ToastProvider>
        <ApiProvider fallback={Loading}>
          <RouterProvider router={router} />
        </ApiProvider>
      </ToastProvider>
    </MotionConfig>
  </StrictMode>,
);
