import { useEffect, useRef, useState } from "react";
import { AUTH_REQUIRED, api, isDevMode } from "./api";
import { todayKey } from "./format";
import type { Tab } from "./types";
import { AnalyticsTab } from "./components/AnalyticsTab";
import { BottomNav } from "./components/BottomNav";
import { ImportTab } from "./components/ImportTab";
import { JournalTab } from "./components/JournalTab";
import { LoginScreen } from "./components/LoginScreen";
import { PresetsTab } from "./components/PresetsTab";
import { WeightTab } from "./components/WeightTab";

const PREFS_KEY = "chronicles-ui";

type Prefs = { chartRange: 7 | 30; weightMode: "cal" | "dyn" };

function loadPrefs(): Prefs {
  try {
    const saved = JSON.parse(localStorage.getItem(PREFS_KEY) ?? "{}") as Partial<Prefs>;
    return { chartRange: saved.chartRange === 30 ? 30 : 7, weightMode: saved.weightMode === "dyn" ? "dyn" : "cal" };
  } catch {
    return { chartRange: 7, weightMode: "cal" };
  }
}

export type Shared = {
  date: string;
  setDate: (date: string) => void;
  calMonth: string;
  setCalMonth: (month: string) => void;
  goTo: (tab: Tab) => void;
  toast: (message: string) => void;
  logout: (() => void) | null;
};

type Access = "checking" | "open" | "signed-in" | "signed-out";

export function App() {
  const [access, setAccess] = useState<Access>("checking");

  useEffect(() => {
    api
      .me()
      .then((state) => setAccess(!state.enabled ? "open" : state.authenticated ? "signed-in" : "signed-out"))
      .catch(() => setAccess("signed-in"));
    const onAuthRequired = () => setAccess("signed-out");
    window.addEventListener(AUTH_REQUIRED, onAuthRequired);
    return () => window.removeEventListener(AUTH_REQUIRED, onAuthRequired);
  }, []);

  async function logout() {
    await api.logout().catch(() => undefined);
    setAccess("signed-out");
  }

  if (access === "checking") return null;
  if (access === "signed-out") return <LoginScreen onSuccess={() => setAccess("signed-in")} />;
  return <Tracker logout={access === "signed-in" ? () => void logout() : null} />;
}

function Tracker({ logout }: { logout: (() => void) | null }) {
  const [tab, setTab] = useState<Tab>("journal");
  const [date, setDate] = useState(todayKey);
  const [calMonth, setCalMonth] = useState(() => todayKey().slice(0, 7));
  const [prefs, setPrefs] = useState<Prefs>(loadPrefs);
  const [toastText, setToastText] = useState("");
  const [toastShown, setToastShown] = useState(false);
  const toastTimer = useRef<number>();

  useEffect(() => {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  }, [prefs]);

  function toast(message: string) {
    setToastText(message);
    setToastShown(true);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastShown(false), 2200);
  }

  const shared: Shared = { date, setDate, calMonth, setCalMonth, goTo: setTab, toast, logout };

  return (
    <>
      <div className={`toast${toastShown ? " show" : ""}`}>{toastText}</div>
      <div className="app-shell">
        {isDevMode() && <div className="dev-banner">DEV-режим · тестовые данные</div>}
        <main className="app">
          {tab === "journal" && <JournalTab {...shared} />}
          {tab === "import" && <ImportTab {...shared} />}
          {tab === "analytics" && (
            <AnalyticsTab {...shared} range={prefs.chartRange} setRange={(chartRange) => setPrefs({ ...prefs, chartRange })} />
          )}
          {tab === "weight" && <WeightTab {...shared} mode={prefs.weightMode} setMode={(weightMode) => setPrefs({ ...prefs, weightMode })} />}
          {tab === "presets" && <PresetsTab {...shared} />}
        </main>
      </div>
      <BottomNav tab={tab} onChange={setTab} />
    </>
  );
}
