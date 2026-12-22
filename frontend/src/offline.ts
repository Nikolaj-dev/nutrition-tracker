import type { Dashboard, Entry, EntryDraft, Weight } from "./types";

/**
 * Offline support: GET answers are cached in localStorage and served when the server is unreachable;
 * journal edits made meanwhile wait in an outbox and are replayed in order once it is back.
 */

const CACHE_PREFIX = "anemobook-cache:";
const CACHE_INDEX = "anemobook-cache-index";
const CACHE_LIMIT = 120;
const OUTBOX_KEY = "anemobook-outbox";
const LAST_SYNC_KEY = "anemobook-last-sync";
const LAST_ONLINE_KEY = "anemobook-last-online";
const OFFLINE_ID = "offline-";

export const NETWORK_EVENT = "anemobook-network";
export const SYNCED_EVENT = "anemobook-synced";

export type Op = {
  id: string;
  method: "POST" | "PUT" | "DELETE";
  path: string;
  body?: unknown;
  dev: boolean;
  label: string;
};

export type NetworkState = { offline: boolean; pending: number };

/** Thrown when the server can't be reached at all (as opposed to answering with an error). */
export class NetworkError extends Error {
  constructor() {
    super("Сервер недоступен");
  }
}

let offline = false;

export function networkState(): NetworkState {
  return { offline, pending: outbox().length };
}

/** ISO times of the last replayed outbox and of the last answer from the server; null when there was none yet. */
export function syncTimes(): { lastSync: string | null; lastOnline: string | null } {
  return { lastSync: localStorage.getItem(LAST_SYNC_KEY), lastOnline: localStorage.getItem(LAST_ONLINE_KEY) };
}

export function setOffline(next: boolean): void {
  if (!next) localStorage.setItem(LAST_ONLINE_KEY, new Date().toISOString());
  if (offline === next) return;
  offline = next;
  announce();
}

export function announce(): void {
  window.dispatchEvent(new CustomEvent<NetworkState>(NETWORK_EVENT, { detail: networkState() }));
}

function cacheKey(path: string, dev: boolean): string {
  return `${CACHE_PREFIX}${dev ? "dev:" : ""}${path}`;
}

export function readCache<T>(path: string, dev: boolean): T | null {
  try {
    const raw = localStorage.getItem(cacheKey(path, dev));
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function writeCache(path: string, dev: boolean, data: unknown): void {
  const key = cacheKey(path, dev);
  try {
    localStorage.setItem(key, JSON.stringify(data));
    const index = (JSON.parse(localStorage.getItem(CACHE_INDEX) ?? "[]") as string[]).filter((item) => item !== key);
    index.push(key);
    for (const old of index.splice(0, Math.max(0, index.length - CACHE_LIMIT))) localStorage.removeItem(old);
    localStorage.setItem(CACHE_INDEX, JSON.stringify(index));
  } catch {
    // Storage full: the app keeps working online, just without this answer cached.
  }
}

export function outbox(): Op[] {
  try {
    return JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? "[]") as Op[];
  } catch {
    return [];
  }
}

function saveOutbox(ops: Op[]): void {
  localStorage.setItem(OUTBOX_KEY, JSON.stringify(ops));
  announce();
}

export function enqueue(op: Omit<Op, "id">): void {
  saveOutbox([...outbox(), { ...op, id: newId() }]);
}

export function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export function isOfflineEntry(id: string): boolean {
  return id.startsWith(OFFLINE_ID);
}

function dashboardPath(date: string): string {
  return `/api/dashboard/today?date=${date}`;
}

function defaultWater(draft: EntryDraft): number {
  if (draft.water_ml != null) return draft.water_ml;
  if (draft.entry_type !== "drink") return 0;
  return Math.max(0, draft.grams_est - (draft.protein + draft.fat + draft.carbs + draft.fiber));
}

export function offlineEntry(draft: EntryDraft, clientId: string): Entry {
  return { ...draft, id: `${OFFLINE_ID}${clientId}`, water_ml: defaultWater(draft) };
}

function recount(day: Dashboard, entries: Entry[], waterExtra: number): Dashboard {
  const sum = (pick: (entry: Entry) => number) => entries.reduce((total, entry) => total + pick(entry), 0);
  const eaten = sum((entry) => entry.calories);
  const drinks = sum((entry) => entry.water_ml ?? 0);
  const target = day.targets.daily_calorie_target;
  const liquid = drinks + waterExtra;
  return {
    ...day,
    entries: [...entries].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at)),
    eaten_calories: eaten,
    calories_dev: sum((entry) => entry.calories_dev),
    protein: sum((entry) => entry.protein),
    fat: sum((entry) => entry.fat),
    carbs: sum((entry) => entry.carbs),
    fiber: sum((entry) => entry.fiber),
    remaining_calories: target - eaten,
    percent: target > 0 ? Math.round((eaten / target) * 100) : 0,
    in_norm: eaten >= day.targets.calorie_corridor_min && eaten <= target,
    drinks_ml: drinks,
    water_extra_ml: waterExtra,
    liquid_ml: liquid,
    liquid_percent: day.targets.daily_water_target_ml > 0 ? Math.round((liquid / day.targets.daily_water_target_ml) * 100) : 0,
  };
}

/** Applies a local change to the cached day so the journal shows it at once; returns the new day if it was cached. */
export function patchDay(date: string, dev: boolean, change: (entries: Entry[], water: number) => [Entry[], number]): Dashboard | null {
  const day = readCache<Dashboard>(dashboardPath(date), dev);
  if (!day) return null;
  const [entries, water] = change(day.entries, day.water_extra_ml);
  const next = recount(day, entries, Math.max(0, water));
  writeCache(dashboardPath(date), dev, next);
  return next;
}

export function patchWeights(dev: boolean, change: (weights: Weight[]) => Weight[]): void {
  const cached = readCache<{ weights: Weight[] }>("/api/weights", dev);
  if (cached) writeCache("/api/weights", dev, { weights: change(cached.weights) });
}

/** For an entry that only exists in the outbox, edits rewrite the queued create instead of queueing more work. */
export function rewriteQueuedCreate(entryId: string, body: EntryDraft | null): boolean {
  const clientId = entryId.slice(OFFLINE_ID.length);
  const ops = outbox();
  const index = ops.findIndex((op) => op.method === "POST" && op.path === "/api/entries" && (op.body as EntryDraft).client_id === clientId);
  if (index < 0) return false;
  if (body === null) ops.splice(index, 1);
  else ops[index] = { ...ops[index], body: { ...body, client_id: clientId } };
  saveOutbox(ops);
  return true;
}

type Sender = (op: Op) => Promise<void>;
let flushing: Promise<number> | null = null;

/** Replays the outbox in order; stops at the first network failure, drops requests the server rejects. */
export function flush(send: Sender, onRejected: (op: Op, reason: unknown) => void): Promise<number> {
  if (flushing) return flushing;
  flushing = (async () => {
    let sent = 0;
    for (;;) {
      const [op] = outbox();
      if (!op) break;
      try {
        await send(op);
      } catch (reason) {
        if (reason instanceof NetworkError) break;
        onRejected(op, reason);
      }
      saveOutbox(outbox().filter((item) => item.id !== op.id));
      sent += 1;
    }
    if (sent > 0) {
      localStorage.setItem(LAST_SYNC_KEY, new Date().toISOString());
      window.dispatchEvent(new CustomEvent(SYNCED_EVENT, { detail: sent }));
    }
    return sent;
  })().finally(() => {
    flushing = null;
  });
  return flushing;
}
