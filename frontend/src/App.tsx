import { useEffect, useRef, useState } from "react";
import { AUTH_REQUIRED, api, isDevMode, messageOf, startSync } from "./api";
import { NETWORK_EVENT, type NetworkState, SYNCED_EVENT, networkState } from "./offline";
import { todayKey } from "./format";
import type { SettingsSection, Tab } from "./types";
import { AnalyticsTab } from "./components/AnalyticsTab";
import { BottomNav } from "./components/BottomNav";
import { ChatTab } from "./components/ChatTab";
import { JournalTab } from "./components/JournalTab";
import { LoginScreen } from "./components/LoginScreen";
import { MenuTab } from "./components/MenuTab";
import { SettingsTab } from "./components/SettingsTab";
import { WeightTab } from "./components/WeightTab";

const PREFS_KEY = "chronicles-ui";
const UNDO_MS = 5000;

type Prefs = { chartRange: 7 | 30; weightMode: "cal" | "dyn" };

const TABS: readonly Tab[] = ["journal", "chat", "menu", "analytics", "weight", "settings"];

/** tabFromUrl — вкладка из hash адреса (#journal и т.д.). Старый адрес #presets открывает меню. Неизвестный hash открывает журнал. */
function tabFromUrl(): Tab {
  const hash = window.location.hash.slice(1);
  if (hash === "presets") return "menu";
  return TABS.includes(hash as Tab) ? (hash as Tab) : "journal";
}

/** loadPrefs — запоминает диапазон графиков и режим веса из localStorage. Битый JSON даёт значения по умолчанию. */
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
  openSettings: (section: SettingsSection) => void;
  startAddFood: () => void;
  toast: (message: string) => void;
  deferDelete: (message: string, commit: () => Promise<void>, undo: () => void) => void;
  logout: (() => void) | null;
};

type Access = "checking" | "open" | "signed-in" | "signed-out";

/** App — корень: проверяет сессию, показывает вход или Tracker. При событии AUTH_REQUIRED снова открывает логин. */
export function App() {
  const [access, setAccess] = useState<Access>("checking");

  useEffect(() => {
    api
      .me()
      .then((state) => setAccess(!state.enabled ? "open" : state.authenticated ? "signed-in" : "signed-out"))
      .catch(() => setAccess("signed-in"));
    /** onAuthRequired — сервер ответил 401: показываем экран входа. */
    const onAuthRequired = () => setAccess("signed-out");
    window.addEventListener(AUTH_REQUIRED, onAuthRequired);
    return () => window.removeEventListener(AUTH_REQUIRED, onAuthRequired);
  }, []);

  /** logout — выход на сервере и возврат к экрану входа. Ошибку logout игнорируем: сессия всё равно сбрасывается локально. */
  async function logout() {
    await api.logout().catch(() => undefined);
    setAccess("signed-out");
  }

  if (access === "checking") return <div className="boot-screen">Загрузка AnemoBook…</div>;
  if (access === "signed-out") return <LoginScreen onSuccess={() => setAccess("signed-in")} />;
  return <Tracker logout={access === "signed-in" ? () => void logout() : null} />;
}

type Snack = { message: string; undo: () => void };
type PendingDelete = { commit: () => Promise<void>; timer: number };

/** Tracker — оболочка приложения: вкладки, выбранный день, тосты, отложенное удаление и баннер сети. */
function Tracker({ logout }: { logout: (() => void) | null }) {
  const [tab, setTab] = useState<Tab>(tabFromUrl);
  const [mounted, setMounted] = useState<Tab[]>(() => [tabFromUrl()]);
  const [date, setDate] = useState(todayKey);
  const [calMonth, setCalMonth] = useState(() => todayKey().slice(0, 7));
  const [prefs, setPrefs] = useState<Prefs>(loadPrefs);
  const [settingsFocus, setSettingsFocus] = useState<SettingsSection | null>(null);
  const [addFoodIntent, setAddFoodIntent] = useState(false);
  const [toastText, setToastText] = useState("");
  const [toastShown, setToastShown] = useState(false);
  const [snack, setSnack] = useState<Snack | null>(null);
  const [network, setNetwork] = useState<NetworkState>(networkState);
  const toastTimer = useRef<number>();
  const pending = useRef<PendingDelete | null>(null);
  const returnTab = useRef<Tab>("journal");

  useEffect(() => {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  }, [prefs]);

  useEffect(() => {
    // replaceState keeps history.state, which overlays rely on for the back gesture.
    if (window.location.hash !== `#${tab}`) window.history.replaceState(window.history.state, "", `#${tab}`);
  }, [tab]);

  useEffect(() => {
    /** onHash — адрес сменился без перезагрузки: открываем вкладку, в том числе старый #presets как меню. */
    const onHash = () => {
      const next = tabFromUrl();
      setMounted((current) => (current.includes(next) || next === "chat" ? current : [...current, next]));
      setTab(next);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  /** toast — короткое сообщение поверх экрана на ~2 с. Повторный вызов сбрасывает таймер. */
  function toast(message: string) {
    setToastText(message);
    setToastShown(true);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastShown(false), 2200);
  }

  /** flushDelete — сразу выполняет отложенное удаление, если оно ещё ждало «Отменить». */
  function flushDelete() {
    const current = pending.current;
    if (!current) return;
    pending.current = null;
    window.clearTimeout(current.timer);
    setSnack(null);
    current.commit().catch((reason) => toast(messageOf(reason, "Не удалось удалить")));
  }

  /** deferDelete — показывает снэкбар с отменой на 5 с; предыдущее удаление при этом сразу подтверждается. */
  function deferDelete(message: string, commit: () => Promise<void>, undo: () => void) {
    flushDelete();
    const timer = window.setTimeout(flushDelete, UNDO_MS);
    pending.current = { commit, timer };
    setSnack({
      message,
      undo: () => {
        window.clearTimeout(timer);
        pending.current = null;
        setSnack(null);
        undo();
      },
    });
  }

  useEffect(() => {
    /** onNetwork — офлайн-очередь сообщила, есть ли связь и сколько изменений ждёт отправки. */
    const onNetwork = (event: Event) => setNetwork((event as CustomEvent<NetworkState>).detail);
    /** onSynced — очередь дошла до сервера: показываем, сколько изменений ушло. */
    const onSynced = (event: Event) => toast(`☁️ Синхронизировано изменений: ${(event as CustomEvent<number>).detail}`);
    window.addEventListener(NETWORK_EVENT, onNetwork);
    window.addEventListener(SYNCED_EVENT, onSynced);
    const stop = startSync(toast);
    return () => {
      stop();
      window.removeEventListener(NETWORK_EVENT, onNetwork);
      window.removeEventListener(SYNCED_EVENT, onSynced);
    };
  }, []);

  useEffect(() => {
    /** onHide — вкладку свернули: сразу досылаем отложенное удаление, пока его ещё можно отменить на экране. */
    const onHide = () => document.visibilityState === "hidden" && flushDelete();
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, []);

  /** goTo — переключает вкладку. Уход с настроек сбрасывает фокус секции; чат запоминает, куда вернуться. */
  function goTo(next: Tab) {
    if (next !== "settings") setSettingsFocus(null);
    if (next === "chat" && tab !== "chat") returnTab.current = tab;
    setMounted((current) => (current.includes(next) || next === "chat" ? current : [...current, next]));
    setTab(next);
  }

  const shared: Shared = {
    date,
    setDate,
    calMonth,
    setCalMonth,
    goTo,
    openSettings: (section) => {
      setSettingsFocus(section);
      goTo("settings");
    },
    startAddFood: () => {
      setAddFoodIntent(true);
      goTo("journal");
    },
    toast,
    deferDelete,
    logout,
  };

  return (
    <>
      {isDevMode() && (
        <div className="dev-flag" aria-label="DEV-режим: тестовые данные">
          <span>DEV · тестовые данные</span>
        </div>
      )}
      {(network.offline || network.pending > 0) && (
        <div className={`net-flag${network.offline ? " offline" : ""}`} role="status">
          {network.offline ? "Нет связи с сервером — показываю сохранённое" : "Синхронизирую…"}
          {network.pending > 0 && ` · в очереди: ${network.pending}`}
        </div>
      )}
      <div className={`toast${toastShown ? " show" : ""}`}>{toastText}</div>
      {tab === "chat" && <ChatTab {...shared} onClose={() => goTo(returnTab.current)} />}
      <main className="app" hidden={tab === "chat"}>
        {mounted.includes("journal") && (
          <div hidden={tab !== "journal"}>
            <JournalTab {...shared} active={tab === "journal"} addIntent={addFoodIntent} clearAddIntent={() => setAddFoodIntent(false)} />
          </div>
        )}
        {mounted.includes("menu") && (
          <div hidden={tab !== "menu"}>
            <MenuTab {...shared} active={tab === "menu"} />
          </div>
        )}
        {mounted.includes("analytics") && (
          <div hidden={tab !== "analytics"}>
            <AnalyticsTab
              {...shared}
              active={tab === "analytics"}
              range={prefs.chartRange}
              setRange={(chartRange) => setPrefs({ ...prefs, chartRange })}
            />
          </div>
        )}
        {mounted.includes("weight") && (
          <div hidden={tab !== "weight"}>
            <WeightTab {...shared} active={tab === "weight"} mode={prefs.weightMode} setMode={(weightMode) => setPrefs({ ...prefs, weightMode })} />
          </div>
        )}
        {mounted.includes("settings") && (
          <div hidden={tab !== "settings"}>
            <SettingsTab {...shared} active={tab === "settings"} focus={settingsFocus} />
          </div>
        )}
      </main>
      {snack && (
        <div className="snackbar" role="status">
          <span>{snack.message}</span>
          <button type="button" onClick={snack.undo}>Отменить</button>
          <div className="snackbar-timer" style={{ animationDuration: `${UNDO_MS}ms` }} />
        </div>
      )}
      {tab !== "chat" && <BottomNav tab={tab} onChange={goTo} />}
    </>
  );
}
