import type { BulkResult, Dashboard, EntryDraft, History, ProductCatalog, QuickEntry, Settings, SyncAction, SyncStatus } from "./types";

type ErrorBody = { detail?: unknown };

function errorMessage(body: ErrorBody | null, status: number): string {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item) return String(item.msg);
        return "Проверьте поля формы";
      })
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
      ...init?.headers,
    },
  });
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  const body = text ? (JSON.parse(text) as T & ErrorBody) : null;
  if (!response.ok) throw new Error(errorMessage(body, response.status));
  return body as T;
}

export function getDashboard(date: string): Promise<Dashboard> {
  return request(`/api/dashboard/today?date=${date}`);
}

export function getHistory(days: 7 | 30): Promise<History> {
  return request(`/api/analytics/history?days=${days}`);
}

export function getSettings(): Promise<Settings> {
  return request("/api/settings");
}

export function patchSettings(body: Partial<Omit<Settings, "updated_at">>): Promise<Settings> {
  return request("/api/settings", { method: "PATCH", body: JSON.stringify(body) });
}

export function createEntry(body: EntryDraft): Promise<unknown> {
  return request("/api/entries", { method: "POST", body: JSON.stringify(body) });
}

export function importEntries(text: string): Promise<SyncAction> {
  return request("/api/entries/import", { method: "POST", body: JSON.stringify({ text }) });
}

export function parseFood(text: string): Promise<{ entries: QuickEntry[] }> {
  return request("/api/entries/parse", { method: "POST", body: JSON.stringify({ text }) });
}

export async function transcribeSpeech(audio: Blob): Promise<{ text: string }> {
  const response = await fetch("/api/entries/transcribe", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": audio.type || "audio/webm" },
    body: audio,
  });
  const text = await response.text();
  const body = text ? (JSON.parse(text) as { text?: string; detail?: unknown }) : null;
  if (!response.ok) throw new Error(errorMessage(body, response.status));
  return { text: body?.text ?? "" };
}

export function saveBulk(entries: QuickEntry[]): Promise<BulkResult> {
  return request("/api/entries/bulk", { method: "POST", body: JSON.stringify({ entries }) });
}

export function deleteEntry(id: string): Promise<void> {
  return request(`/api/entries/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function syncNow(): Promise<SyncAction> {
  return request("/api/sync/now", { method: "POST" });
}

export function restoreAll(): Promise<SyncAction> {
  return request("/api/sync/restore-all", { method: "POST" });
}

export function getSyncStatus(): Promise<SyncStatus> {
  return request("/api/sync/status");
}

export function getProducts(): Promise<ProductCatalog> {
  return request("/api/products");
}
