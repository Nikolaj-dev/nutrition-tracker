import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import {
  createEntry,
  deleteEntry,
  getDashboard,
  getHistory,
  getSettings,
  getSyncStatus,
  importEntries,
  parseFood,
  patchSettings,
  transcribeSpeech,
  getProducts,
  restoreAll,
  saveBulk,
  syncNow,
} from "../api";
import { parsePastedEntries } from "../inboxPaste";
import type { BulkResult, Entry, EntryDraft, QuickEntry, Settings, SyncAction, SyncStatus } from "../types";
import { buildDemoEntries, buildSettings, dashboardFor, entryFromDraft, historyFor, productsFor } from "./model";

const STORAGE_KEY = "nutrition-dev-mode";

export type DataApi = {
  getDashboard: typeof getDashboard;
  getHistory: typeof getHistory;
  getSettings: typeof getSettings;
  patchSettings: typeof patchSettings;
  createEntry: typeof createEntry;
  importEntries: typeof importEntries;
  parseFood: typeof parseFood;
  transcribeSpeech: typeof transcribeSpeech;
  saveBulk: typeof saveBulk;
  deleteEntry: typeof deleteEntry;
  syncNow: typeof syncNow;
  restoreAll: typeof restoreAll;
  getSyncStatus: typeof getSyncStatus;
  getProducts: typeof getProducts;
};

const liveApi: DataApi = {
  getDashboard,
  getHistory,
  getSettings,
  patchSettings,
  createEntry,
  importEntries,
  parseFood,
  transcribeSpeech,
  saveBulk,
  deleteEntry,
  syncNow,
  restoreAll,
  getSyncStatus,
  getProducts,
};

const DataContext = createContext<DataApi>(liveApi);
const DevFlagContext = createContext({ enabled: false, toggle: () => {} });

function devStatus(entries: Entry[], details: string): SyncStatus {
  const stamp = new Date().toISOString();
  return {
    last_sync_at: stamp,
    last_sync_status: "success",
    last_backup_at: null,
    last_backup_status: null,
    entries_count: entries.length,
    recent_logs: [
      {
        id: 1,
        sync_type: "manual_inbox",
        status: "success",
        items_processed: entries.length,
        details,
        created_at: stamp,
      },
    ],
  };
}

const DEV_NOTE = "Dev-режим: показаны тестовые JSON за текущую неделю. База и Google Диск не используются.";

export function AppDataProvider({ children }: { children: ReactNode }) {
  const [enabled, setEnabled] = useState(() => localStorage.getItem(STORAGE_KEY) === "1");
  const [entries, setEntries] = useState<Entry[]>(() => buildDemoEntries());
  const [settings, setSettings] = useState<Settings>(() => buildSettings());

  const devApi = useMemo<DataApi>(
    () => ({
      getDashboard: (date) => Promise.resolve(dashboardFor(entries, settings, date)),
      getHistory: (days) => Promise.resolve(historyFor(entries, settings, days)),
      getSettings: () => Promise.resolve(settings),
      patchSettings: (body) => {
        const next = { ...settings, ...body, updated_at: new Date().toISOString() };
        setSettings(next);
        return Promise.resolve(next);
      },
      createEntry: (draft: EntryDraft) => {
        setEntries((current) => [...current, entryFromDraft(current, draft)]);
        return Promise.resolve(draft);
      },
      importEntries: (text: string) => {
        const incoming = parsePastedEntries(text);
        setEntries((current) => {
          const byId = new Map(current.map((entry) => [entry.id, entry]));
          for (const entry of incoming) byId.set(entry.id, entry);
          return [...byId.values()];
        });
        return Promise.resolve<SyncAction>({
          status: "success",
          items_processed: incoming.length,
          details: `Записано: ${incoming.length}. Dev-режим: база и Google Диск не используются.`,
        });
      },
      parseFood,
      transcribeSpeech,
      saveBulk: (items: QuickEntry[]) => {
        setEntries((current) => {
          const byId = new Map(current.map((entry) => [entry.id, entry]));
          for (const item of items) {
            const consumed = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Qyzylorda" }).format(new Date(item.recorded_at));
            byId.set(item.id, { ...item, consumed_date: consumed, photo_file_id: null });
          }
          return [...byId.values()];
        });
        return Promise.resolve<BulkResult>({
          status: "success",
          items_processed: items.length,
          details: `Записано: ${items.length}.`,
          drive_status: "success",
          drive_details: "Dev-режим: база и Google Диск не используются.",
        });
      },
      deleteEntry: (id) => {
        setEntries((current) => current.filter((entry) => entry.id !== id));
        return Promise.resolve();
      },
      syncNow: () => Promise.resolve<SyncAction>({ status: "success", items_processed: entries.length, details: DEV_NOTE }),
      restoreAll: () => {
        const fresh = buildDemoEntries();
        setEntries(fresh);
        setSettings(buildSettings());
        return Promise.resolve<SyncAction>({ status: "success", items_processed: fresh.length, details: "Тестовые JSON загружены заново." });
      },
      getSyncStatus: () => Promise.resolve(devStatus(entries, DEV_NOTE)),
      getProducts: () => Promise.resolve({ products: productsFor(entries) }),
    }),
    [entries, settings],
  );

  function toggle() {
    setEnabled((value) => {
      const next = !value;
      localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
      if (next) {
        setEntries(buildDemoEntries());
        setSettings(buildSettings());
      }
      return next;
    });
  }

  return (
    <DevFlagContext.Provider value={{ enabled, toggle }}>
      <DataContext.Provider value={enabled ? devApi : liveApi}>{children}</DataContext.Provider>
    </DevFlagContext.Provider>
  );
}

export function useData(): DataApi {
  return useContext(DataContext);
}

export function useDevMode(): { enabled: boolean; toggle: () => void } {
  return useContext(DevFlagContext);
}
