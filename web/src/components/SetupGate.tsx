import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useApi } from "../lib/context";

/** Until every agent has a model, every address leads to the Models page. The server refuses the
 *  other screens' requests too (web/backend/app.py), so this is only the friendly half. */
export function SetupGate({ children }: { children: ReactNode }) {
  const { status } = useApi();
  const { pathname } = useLocation();
  if (!status.ready && pathname !== "/models") return <Navigate to="/models" replace />;
  return <>{children}</>;
}
