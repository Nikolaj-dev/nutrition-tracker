import type {
  AuthState,
  ChatMessage,
  ChatSend,
  ConnectionCheck,
  Dashboard,
  Entry,
  EntryDraft,
  History,
  ImportResult,
  JournalFood,
  LogPage,
  LogSource,
  Month,
  NetworkState,
  PhotoUpload,
  Preset,
  PresetDraft,
  Product,
  ServerHealth,
  ServicesCheck,
  Settings,
  SyncAction,
  SyncStatus,
  Weight,
} from "./types";
import { entryFromFood } from "./foods";
import {
  NetworkError,
  type Op,
  enqueue,
  flush,
  isOfflineEntry,
  newId,
  offlineEntry,
  outbox,
  patchDay,
  patchWeights,
  readCache,
  rewriteQueuedCreate,
  setOffline,
  writeCache,
} from "./offline";

type ErrorBody = { detail?: unknown };

export const AUTH_REQUIRED = "auth-required";

const DEV_KEY = "chronicles-dev";

export function isDevMode(): boolean {
  return localStorage.getItem(DEV_KEY) === "1";
}

export function setDevMode(enabled: boolean): void {
  if (enabled) localStorage.setItem(DEV_KEY, "1");
  else localStorage.removeItem(DEV_KEY);
}

function errorMessage(body: ErrorBody | null, status: number): string {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : "Проверьте поля формы"))
      .join("; ");
  }
  return `Ошибка ${status}`;
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

const GET_TIMEOUT_MS = 12_000;
const SYNC_EVERY_MS = 20_000;
const HEALTH_TIMEOUT_MS = 8_000;

async function request<T>(path: string, init?: RequestInit & { dev?: boolean; timeoutMs?: number }): Promise<T> {
  const { dev = isDevMode(), timeoutMs, ...rest } = init ?? {};
  const abort = new AbortController();
  const timer = timeoutMs ? window.setTimeout(() => abort.abort(), timeoutMs) : undefined;
  let response: Response;
  try {
    response = await fetch(path, {
      ...rest,
      signal: abort.signal,
      headers: {
        Accept: "application/json",
        ...(rest.body ? { "Content-Type": "application/json" } : {}),
        ...(dev ? { "X-Dev-Mode": "1" } : {}),
        ...rest.headers,
      },
    });
  } catch {
    setOffline(true);
    throw new NetworkError();
  } finally {
    window.clearTimeout(timer);
  }
  if (response.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(AUTH_REQUIRED));
  if (response.status === 204) {
    reachable();
    return undefined as T;
  }
  const text = await response.text();
  let body: (T & ErrorBody) | null = null;
  try {
    body = text ? (JSON.parse(text) as T & ErrorBody) : null;
  } catch {
    // The reverse proxy answers 502–504 with a plain page while the backend is down.
    if (response.status >= 502 && response.status <= 504) {
      setOffline(true);
      throw new NetworkError();
    }
    if (!response.ok) throw new ApiError(`Ошибка ${response.status}`, response.status);
  }
  reachable();
  if (!response.ok) throw new ApiError(errorMessage(body, response.status), response.status);
  return body as T;
}

function reachable(): void {
  setOffline(false);
  if (outbox().length > 0) void syncNow().catch(() => undefined);
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/** GET that falls back to the last saved answer while the server is unreachable. */
async function cached<T>(path: string): Promise<T> {
  const dev = isDevMode();
  try {
    const data = await request<T>(path, { dev, timeoutMs: GET_TIMEOUT_MS });
    writeCache(path, dev, data);
    return data;
  } catch (reason) {
    const saved = reason instanceof NetworkError ? readCache<T>(path, dev) : null;
    if (saved === null) throw reason;
    return saved;
  }
}

/** Sends a journal change, or queues it when offline (or when older changes are still waiting, to keep the order). */
async function mutate<T>(op: Omit<Op, "id" | "dev">, optimistic: () => T): Promise<T> {
  const dev = isDevMode();
  if (outbox().length === 0) {
    try {
      return await request<T>(op.path, { method: op.method, body: op.body === undefined ? undefined : JSON.stringify(op.body), dev, timeoutMs: GET_TIMEOUT_MS });
    } catch (reason) {
      if (!(reason instanceof NetworkError)) throw reason;
    }
  }
  const result = optimistic();
  enqueue({ ...op, dev });
  return result;
}

function sendQueued(op: Op): Promise<void> {
  return request<void>(op.path, { method: op.method, body: op.body === undefined ? undefined : JSON.stringify(op.body), dev: op.dev, timeoutMs: GET_TIMEOUT_MS });
}

let rejectedHandler: (message: string) => void = () => undefined;

export function syncNow(): Promise<number> {
  return flush(sendQueued, (op, reason) => {
    if (reason instanceof ApiError && reason.status === 401) throw reason;
    rejectedHandler(`Не синхронизировано «${op.label}»: ${messageOf(reason, "сервер отклонил")}`);
  });
}

/** Retries the outbox when the connection returns, on start and every 20 s; returns the cleanup. */
export function startSync(onRejected: (message: string) => void): () => void {
  rejectedHandler = onRejected;
  const kick = () => {
    if (outbox().length > 0) void syncNow().catch(() => undefined);
  };
  kick();
  const timer = window.setInterval(kick, SYNC_EVERY_MS);
  window.addEventListener("online", kick);
  return () => {
    window.clearInterval(timer);
    window.removeEventListener("online", kick);
  };
}

function entryDate(body: EntryDraft): string {
  return body.consumed_date;
}

export const api = {
  me: () => request<AuthState>("/api/auth/me", { timeoutMs: GET_TIMEOUT_MS }),
  login: (username: string, password: string) => request<AuthState>("/api/auth/login", json("POST", { username, password })),
  logout: () => request<AuthState>("/api/auth/logout", { method: "POST" }),
  dashboard: (date: string) => cached<Dashboard>(`/api/dashboard/today?date=${date}`),
  history: (days: 7 | 30) => cached<History>(`/api/analytics/history?days=${days}`),
  month: (month: string) => cached<Month>(`/api/analytics/month?month=${month}`),
  settings: () => cached<Settings>("/api/settings"),
  importJson: (text: string) => request<ImportResult>("/api/entries/import", { method: "POST", body: text }),
  createEntry: (draft: EntryDraft) => {
    const body = { ...draft, client_id: draft.client_id ?? newId() };
    return mutate<Entry>({ method: "POST", path: "/api/entries", body, label: body.item_name }, () => {
      const entry = offlineEntry(body, body.client_id);
      patchDay(entryDate(body), isDevMode(), (entries, water) => [[...entries, entry], water]);
      return entry;
    });
  },
  updateEntry: (id: string, body: EntryDraft): Promise<Entry> => {
    const replace = (entry: Entry) => patchDay(entryDate(body), isDevMode(), (entries, water) => [entries.map((item) => (item.id === id ? entry : item)), water]);
    if (isOfflineEntry(id)) {
      rewriteQueuedCreate(id, body);
      const entry = { ...offlineEntry(body, id), id };
      replace(entry);
      return Promise.resolve(entry);
    }
    return mutate<Entry>({ method: "PUT", path: `/api/entries/${encodeURIComponent(id)}`, body, label: body.item_name }, () => {
      const entry = { ...offlineEntry(body, id), id };
      replace(entry);
      return entry;
    });
  },
  deleteEntry: (id: string, date?: string, name = "запись"): Promise<void> => {
    const drop = () => {
      if (date) patchDay(date, isDevMode(), (entries, water) => [entries.filter((item) => item.id !== id), water]);
    };
    if (isOfflineEntry(id)) {
      rewriteQueuedCreate(id, null);
      drop();
      return Promise.resolve();
    }
    return mutate<void>({ method: "DELETE", path: `/api/entries/${encodeURIComponent(id)}`, label: `удаление: ${name}` }, drop);
  },
  water: async (date: string, delta_ml: number) => {
    const day = await mutate<Dashboard>({ method: "POST", path: "/api/water", body: { date, delta_ml }, label: `вода ${delta_ml > 0 ? "+" : ""}${delta_ml} мл` }, () => {
      const patched = patchDay(date, isDevMode(), (entries, water) => [entries, water + delta_ml]);
      if (!patched) throw new NetworkError();
      return patched;
    });
    writeCache(`/api/dashboard/today?date=${date}`, isDevMode(), day);
    return day;
  },
  weights: () => cached<{ weights: Weight[] }>("/api/weights"),
  putWeight: (date: string, weight_kg: number) =>
    mutate<Weight>({ method: "PUT", path: `/api/weights/${date}`, body: { weight_kg }, label: `вес ${weight_kg} кг` }, () => {
      patchWeights(isDevMode(), (weights) => [...weights.filter((item) => item.date !== date), { date, weight_kg }].sort((a, b) => a.date.localeCompare(b.date)));
      return { date, weight_kg };
    }),
  deleteWeight: (date: string) =>
    mutate<void>({ method: "DELETE", path: `/api/weights/${date}`, label: `удаление веса за ${date}` }, () =>
      patchWeights(isDevMode(), (weights) => weights.filter((item) => item.date !== date)),
    ),
  presets: () => cached<{ presets: Preset[] }>("/api/presets"),
  chatHistory: () => request<{ configured: boolean; messages: ChatMessage[] }>("/api/chat"),
  chatSend: (body: ChatSend) => request<{ messages: ChatMessage[]; added: number }>("/api/chat", json("POST", body)),
  chatClear: () => request<void>("/api/chat", { method: "DELETE" }),
  journalFoods: () => cached<{ items: JournalFood[] }>("/api/presets/from-journal"),
  createPreset: (body: PresetDraft) => request<Preset>("/api/presets", json("POST", body)),
  updatePreset: (id: number, body: PresetDraft) => request<Preset>(`/api/presets/${id}`, json("PUT", body)),
  deletePreset: (id: number) => request<void>(`/api/presets/${id}`, { method: "DELETE" }),
  applyPreset: async (id: number, date: string): Promise<Entry> => {
    try {
      if (outbox().length === 0) return await request<Entry>(`/api/presets/${id}/apply`, { ...json("POST", { date }), timeoutMs: GET_TIMEOUT_MS });
    } catch (reason) {
      if (!(reason instanceof NetworkError)) throw reason;
    }
    const preset = readCache<{ presets: Preset[] }>("/api/presets", isDevMode())?.presets.find((item) => item.id === id);
    if (!preset) throw new NetworkError();
    return api.createEntry(entryFromFood(preset, date));
  },
  backupNow: () => request<SyncAction>("/api/sync/now", { method: "POST" }),
  restoreAll: () => request<SyncAction>("/api/sync/restore-all", { method: "POST" }),
  restoreDrive: () => request<SyncAction>("/api/sync/restore-drive", { method: "POST" }),
  restoreGithub: () => request<SyncAction>("/api/sync/restore-github", { method: "POST" }),
  exportFull: () => request<unknown>("/api/sync/export"),
  restoreFile: (text: string) => request<SyncAction>("/api/sync/restore-file", { method: "POST", body: text }),
  syncInbox: () => request<SyncAction>("/api/sync/inbox", { method: "POST" }),
  logs: (source: LogSource, errorsOnly: boolean, before?: number) =>
    request<LogPage>(`/api/logs?source=${source}&errors_only=${errorsOnly}${before ? `&before=${before}` : ""}`),
  logsClear: (source: LogSource) => request<void>(`/api/logs?source=${source}`, { method: "DELETE" }),
  logsCheck: () => request<ConnectionCheck>("/api/logs/check", { method: "POST" }),
  network: () => request<NetworkState>("/api/system/network", { timeoutMs: GET_TIMEOUT_MS }),
  setProxy: (use_proxy: boolean) => request<NetworkState>("/api/system/network", json("PUT", { use_proxy })),
  checkServices: () => request<ServicesCheck>("/api/system/check", { method: "POST" }),
  telegramReport: () => request<{ sent: number }>("/api/system/telegram/report", { method: "POST" }),
  health: () => request<ServerHealth>("/api/health", { timeoutMs: HEALTH_TIMEOUT_MS }),
  products: () => request<{ products: Product[] }>("/api/products"),
  productPhotoUpload: (name: string, photo: PhotoUpload) => request<unknown>(`/api/products/image?name=${encodeURIComponent(name)}`, json("PUT", photo)),
  productPhotoDelete: (name: string) => request<void>(`/api/products/image?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  productPhotoSearch: (name: string) => request<{ found: boolean }>(`/api/products/image/search?name=${encodeURIComponent(name)}`, { method: "POST" }),
  productsMerge: (target_id: number, source_ids: number[]) =>
    request<{ name: string; merged: number; days: number }>("/api/products/merge", json("POST", { target_id, source_ids })),
  productRename: (id: number, name: string) => request<{ name: string; days: number }>(`/api/products/${id}`, json("PATCH", { name })),
  syncStatus: () => request<SyncStatus>("/api/sync/status"),
  devReset: () => request<SyncAction>("/api/dev/reset", { method: "POST" }),
};

export function messageOf(reason: unknown, fallback: string): string {
  return reason instanceof Error ? reason.message : fallback;
}
