import { useEffect, useRef } from "react";

/** Lets the system back gesture close a full-screen overlay instead of leaving the app. */
export function useBackClose(key: string, onClose: () => void): { close: () => void; release: () => void } {
  const latest = useRef(onClose);
  latest.current = onClose;

  useEffect(() => {
    if (window.history.state?.overlay !== key) window.history.pushState({ overlay: key }, "");
    const onPop = () => latest.current();
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [key]);

  return {
    close: () => (window.history.state?.overlay === key ? window.history.back() : latest.current()),
    release: () => window.history.replaceState(null, ""),
  };
}
