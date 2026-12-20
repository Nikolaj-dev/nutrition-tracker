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
  PhotoUpload,
  Preset,
  PresetDraft,
  Product,
  Settings,
  SyncAction,
  SyncStatus,
  Weight,
} from "./types";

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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(isDevMode() ? { "X-Dev-Mode": "1" } : {}),
      ...init?.headers,
    },
  });
  if (response.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(AUTH_REQUIRED));
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let body: (T & ErrorBody) | null = null;
  try {
    body = text ? (JSON.parse(text) as T & ErrorBody) : null;
  } catch {
    if (!response.ok) throw new Error(`Ошибка ${response.status}`);
  }
  if (!response.ok) throw new Error(errorMessage(body, response.status));
  return body as T;
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const api = {
  me: () => request<AuthState>("/api/auth/me"),
  login: (username: string, password: string) => request<AuthState>("/api/auth/login", json("POST", { username, password })),
  logout: () => request<AuthState>("/api/auth/logout", { method: "POST" }),
  dashboard: (date: string) => request<Dashboard>(`/api/dashboard/today?date=${date}`),
  history: (days: 7 | 30) => request<History>(`/api/analytics/history?days=${days}`),
  month: (month: string) => request<Month>(`/api/analytics/month?month=${month}`),
  settings: () => request<Settings>("/api/settings"),
  patchSettings: (body: Partial<Omit<Settings, "updated_at">>) => request<Settings>("/api/settings", json("PATCH", body)),
  importJson: (text: string) => request<ImportResult>("/api/entries/import", { method: "POST", body: text }),
  createEntry: (body: EntryDraft) => request<Entry>("/api/entries", json("POST", body)),
  updateEntry: (id: string, body: EntryDraft) => request<Entry>(`/api/entries/${encodeURIComponent(id)}`, json("PUT", body)),
  deleteEntry: (id: string) => request<void>(`/api/entries/${encodeURIComponent(id)}`, { method: "DELETE" }),
  water: (date: string, delta_ml: number) => request<Dashboard>("/api/water", json("POST", { date, delta_ml })),
  weights: () => request<{ weights: Weight[] }>("/api/weights"),
  putWeight: (date: string, weight_kg: number) => request<Weight>(`/api/weights/${date}`, json("PUT", { weight_kg })),
  deleteWeight: (date: string) => request<void>(`/api/weights/${date}`, { method: "DELETE" }),
  presets: () => request<{ presets: Preset[] }>("/api/presets"),
  chatHistory: () => request<{ configured: boolean; messages: ChatMessage[] }>("/api/chat"),
  chatSend: (body: ChatSend) => request<{ messages: ChatMessage[]; added: number }>("/api/chat", json("POST", body)),
  chatClear: () => request<void>("/api/chat", { method: "DELETE" }),
  journalFoods: () => request<{ items: JournalFood[] }>("/api/presets/from-journal"),
  createPreset: (body: PresetDraft) => request<Preset>("/api/presets", json("POST", body)),
  updatePreset: (id: number, body: PresetDraft) => request<Preset>(`/api/presets/${id}`, json("PUT", body)),
  deletePreset: (id: number) => request<void>(`/api/presets/${id}`, { method: "DELETE" }),
  applyPreset: (id: number, date: string) => request<Entry>(`/api/presets/${id}/apply`, json("POST", { date })),
  backupNow: () => request<SyncAction>("/api/sync/now", { method: "POST" }),
  restoreAll: () => request<SyncAction>("/api/sync/restore-all", { method: "POST" }),
  restoreDrive: () => request<SyncAction>("/api/sync/restore-drive", { method: "POST" }),
  logs: (source: LogSource, errorsOnly: boolean, before?: number) =>
    request<LogPage>(`/api/logs?source=${source}&errors_only=${errorsOnly}${before ? `&before=${before}` : ""}`),
  logsClear: (source: LogSource) => request<void>(`/api/logs?source=${source}`, { method: "DELETE" }),
  logsCheck: () => request<ConnectionCheck>("/api/logs/check", { method: "POST" }),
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
