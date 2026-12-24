/** Puts text on the clipboard. false = the browser refused. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Only localhost and https may use the clipboard API: opened any other way, copy like in the old days.
    const back = document.activeElement as HTMLElement | null;
    const el = document.createElement("textarea");
    el.value = text;
    el.style.cssText = "position:fixed;opacity:0";
    document.body.append(el);
    el.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { /* stays false */ }
    el.remove();
    back?.focus({ preventScroll: true });
    return ok;
  }
}
