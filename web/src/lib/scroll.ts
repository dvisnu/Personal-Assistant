import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

const NEAR = 40; // px from the end that still count as "at the end"

/** A scroll area that follows new content only while you are at its end. Scroll up and it leaves you
 *  alone; scroll back down (or press "jump to latest") and it follows again.
 *  Needs two elements: the scrolling box, and one wrapper around everything inside it. */
export function useFollowEnd({ ready = true, start = null, onLeave }: { ready?: boolean; start?: number | null; onLeave?: (top: number | null) => void } = {}) {
  const box = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const following = useRef(start === null);
  const lastTop = useRef(0);
  const [atEnd, setAtEnd] = useState(true);
  const first = useRef({ start, onLeave });
  first.current.onLeave = onLeave;

  const measure = useCallback(() => {
    const el = box.current;
    if (!el) return;
    const left = el.scrollHeight - el.clientHeight - el.scrollTop;
    if (left <= NEAR) following.current = true;
    else if (el.scrollTop < lastTop.current - 1) following.current = false; // only YOU move it up
    lastTop.current = el.scrollTop;
    setAtEnd(left <= NEAR);
  }, []);

  const settle = useCallback(() => {
    const el = box.current;
    if (!el) return;
    if (following.current) el.scrollTop = el.scrollHeight;
    measure();
  }, [measure]);

  useLayoutEffect(() => {
    const el = box.current, inner = content.current;
    if (!ready || !el || !inner) return;
    if (first.current.start !== null) {
      el.scrollTop = lastTop.current = first.current.start;
      first.current.start = null;
    }
    settle();
    // Growing text, an extra card, a taller message box, a resized window: all end up here.
    const ro = new ResizeObserver(settle);
    ro.observe(el);
    ro.observe(inner);
    el.addEventListener("scroll", measure, { passive: true });
    return () => { ro.disconnect(); el.removeEventListener("scroll", measure); };
  }, [ready, settle, measure]);

  useLayoutEffect(() => {
    const state = first.current;
    return () => state.onLeave?.(following.current ? null : lastTop.current);
  }, []);

  const toEnd = useCallback((smooth = false) => {
    following.current = true;
    const el = box.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth && !calm() ? "smooth" : "auto" });
  }, []);

  return { box, content, atEnd, toEnd };
}

/** false once the screen is gone: an answer that arrives late must not navigate or rewrite the URL. */
export function useMounted() {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return mounted;
}

/** A scroll area that is where you left it when you come back. A new one starts at the top. */
const tops = new Map<string, number>();
export function useKeptScroll<E extends HTMLElement>(name: string) {
  const box = useRef<E>(null);
  useLayoutEffect(() => { if (box.current) box.current.scrollTop = tops.get(name) ?? 0; }, [name]);
  const onScroll = useCallback((e: { target: EventTarget; currentTarget: E }) => {
    if (e.target === e.currentTarget) tops.set(name, e.currentTarget.scrollTop);
  }, [name]);
  return { ref: box, onScroll };
}

export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
