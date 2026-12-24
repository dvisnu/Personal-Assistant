import { useSyncExternalStore } from "react";
import { useStored } from "./query";

/** "" = the same as Windows. index.html applies the saved choice before the first paint. */
export type Theme = "" | "light" | "dark";
const KEY = "argus.theme";

function apply(theme: Theme) {
  if (theme) document.documentElement.dataset.mode = theme;
  else delete document.documentElement.dataset.mode;
}

const media = matchMedia("(prefers-color-scheme: dark)");
const onSystem = (l: () => void) => { media.addEventListener("change", l); return () => media.removeEventListener("change", l); };

export function useTheme() {
  const [theme, set] = useStored<Theme>(KEY, "");
  const system = useSyncExternalStore(onSystem, () => media.matches);
  return { theme, dark: theme ? theme === "dark" : system, setTheme: (t: Theme) => { apply(t); set(t); } };
}
