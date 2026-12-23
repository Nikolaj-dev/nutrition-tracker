import { useEffect, useRef } from "react";

/** useBackClose — системная кнопка «назад» закрывает полноэкранный слой (чат, журнал событий), а не всё приложение. Кладёт overlay в history и слушает popstate. */
export function useBackClose(key: string, onClose: () => void): { close: () => void; release: () => void } {
  const latest = useRef(onClose);
  latest.current = onClose;

  useEffect(() => {
    if (window.history.state?.overlay !== key) window.history.pushState({ overlay: key }, "");
    /** onPop — системная кнопка «назад» закрывает открытую шторку. */
    const onPop = () => latest.current();
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [key]);

  return {
    close: () => (window.history.state?.overlay === key ? window.history.back() : latest.current()),
    release: () => window.history.replaceState(null, ""),
  };
}
