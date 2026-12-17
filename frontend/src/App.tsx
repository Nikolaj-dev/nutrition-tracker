import { useState } from "react";
import type { Tab } from "./types";
import { BottomNav } from "./components/BottomNav";
import { DynamicsView } from "./components/DynamicsView";
import { SystemView } from "./components/SystemView";
import { TodayView } from "./components/TodayView";

export function App() {
  const [tab, setTab] = useState<Tab>("today");

  return (
    <div className="mx-auto min-h-dvh max-w-md px-4 pb-28 pt-5">
      {tab === "today" && <TodayView />}
      {tab === "dynamics" && <DynamicsView />}
      {tab === "system" && <SystemView />}
      <BottomNav tab={tab} onChange={setTab} />
    </div>
  );
}
