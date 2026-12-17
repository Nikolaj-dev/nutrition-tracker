import { useState } from "react";
import type { Tab } from "./types";
import { BottomNav } from "./components/BottomNav";
import { DynamicsView } from "./components/DynamicsView";
import { ProductsView } from "./components/ProductsView";
import { SystemView } from "./components/SystemView";
import { TodayView } from "./components/TodayView";
import { useDevMode } from "./dev/DevMode";

export function App() {
  const [tab, setTab] = useState<Tab>("today");
  const { enabled, toggle } = useDevMode();

  return (
    <div className="mx-auto min-h-dvh max-w-md px-4 pb-28 pt-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <button
          type="button"
          aria-pressed={enabled}
          onClick={toggle}
          className={`min-h-11 rounded-2xl px-4 text-sm font-semibold ${enabled ? "bg-warning text-ink" : "border border-white/15 text-slate-300"}`}
        >
          dev режим
        </button>
        {enabled && <span className="text-right text-xs text-slate-400">тестовые JSON, без базы</span>}
      </div>
      {tab === "today" && <TodayView />}
      {tab === "dynamics" && <DynamicsView />}
      {tab === "products" && <ProductsView />}
      {tab === "system" && <SystemView />}
      <BottomNav tab={tab} onChange={setTab} />
    </div>
  );
}
