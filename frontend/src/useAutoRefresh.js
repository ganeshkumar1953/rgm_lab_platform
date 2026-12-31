import { useEffect, useRef } from "react";

/**
 * Periodically invokes `callback` while the tab is visible and no dropdown is open,
 * and triggers an immediate refresh when the tab regains focus/visibility.
 */
export default function useAutoRefresh(callback, intervalMs = 5000, enabled = true) {
  const cbRef = useRef(callback);
  const inFlightRef = useRef(false);

  useEffect(() => {
    cbRef.current = callback;
  }, [callback]);

  useEffect(() => {
    if (!enabled) return;

    async function runTick() {
      if (document.hidden) return;
      if (document.activeElement && document.activeElement.tagName === "SELECT") {
        return;
      }
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      try {
        await cbRef.current();
      } catch {
        // Silent background refresh ignores transient errors
      } finally {
        inFlightRef.current = false;
      }
    }

    const timer = setInterval(runTick, intervalMs);
    const onVisibility = () => {
      if (!document.hidden) runTick();
    };
    const onFocus = () => runTick();

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", onFocus);

    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", onFocus);
    };
  }, [intervalMs, enabled]);
}
