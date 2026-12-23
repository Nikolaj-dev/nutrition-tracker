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

/** isDevMode — включён ли DEV-режим тестовых данных. Читает флаг из localStorage, заголовок X-Dev-Mode тогда уходит на сервер. */
export function isDevMode(): boolean {
  return localStorage.getItem(DEV_KEY) === "1";
}

/** setDevMode — включает или выключает DEV-режим в localStorage. После смены страница перезагружается в настройках. */
export function setDevMode(enabled: boolean): void {
  if (enabled) localStorage.setItem(DEV_KEY, "1");
  else localStorage.removeItem(DEV_KEY);
}

/** errorMessage — человекочитаемая ошибка из тела ответа API. Строковый detail оставляем, список полей FastAPI склеиваем через «;». */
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

/** ApiError — ответ сервера с ошибкой: текст для тоста и HTTP-статус. По статусу 401 приложение открывает экран входа. */
export class ApiError extends Error {
  /** constructor — сохраняет сообщение и статус, чтобы вызывающий код отличал отказ сервера от обрыва сети. */
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

const GET_TIMEOUT_MS = 12_000;
const SYNC_EVERY_MS = 20_000;
const HEALTH_TIMEOUT_MS = 8_000;

/** request — общий fetch к API: JSON, таймаут, DEV-заголовок. Обрыв сети и страницы 502–504 переводят приложение в офлайн. */
async function request<T>(path: string, init?: RequestInit & { dev?: boolean; timeoutMs?: number }): Promise<T> {
  const { dev = isDevMode(), timeoutMs, ...requestInit } = init ?? {};
  const abort = new AbortController();
  const timer = timeoutMs ? window.setTimeout(() => abort.abort(), timeoutMs) : undefined;
  let response: Response;
  try {
    response = await fetch(path, {
      ...requestInit,
      signal: abort.signal,
      headers: {
        Accept: "application/json",
        ...(requestInit.body ? { "Content-Type": "application/json" } : {}),
        ...(dev ? { "X-Dev-Mode": "1" } : {}),
        ...requestInit.headers,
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

/** reachable — сервер ответил: снимает офлайн и, если в очереди есть правки, сразу запускает syncNow. */
function reachable(): void {
  setOffline(false);
  if (outbox().length > 0) void syncNow().catch(() => undefined);
}

/** json — тело запроса с методом и JSON-телом для POST/PUT настроек, чата и каталога. */
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/** peekCache — последний сохранённый GET этого пути. Экран рисует его сразу, пока сервер ещё отвечает. */
export function peekCache<T>(path: string): T | null {
  return readCache<T>(path, isDevMode());
}

/** cached — GET с записью в localStorage; если сервер недоступен, отдаёт последний сохранённый ответ. */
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

/** mutate — отправляет правку журнала сразу или ставит в очередь, если нет сети или уже ждут более ранние изменения. При очереди сразу применяет optimistic к кэшу. */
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

/** sendQueued — досылает одну операцию из очереди тем же request, с DEV-режимом, который был в момент постановки. */
function sendQueued(op: Op): Promise<void> {
  return request<void>(op.path, { method: op.method, body: op.body === undefined ? undefined : JSON.stringify(op.body), dev: op.dev, timeoutMs: GET_TIMEOUT_MS });
}

let rejectedHandler: (message: string) => void = () => undefined;

/** syncNow — проигрывает очередь офлайн-правок. Отказ 401 пробрасывает, остальные отказы сервера показывает через rejectedHandler. */
export function syncNow(): Promise<number> {
  return flush(sendQueued, (op, reason) => {
    if (reason instanceof ApiError && reason.status === 401) throw reason;
    rejectedHandler(`Не синхронизировано «${op.label}»: ${messageOf(reason, "сервер отклонил")}`);
  });
}

/** startSync — повтор очереди при старте, каждые 20 с и когда браузер снова online. Возвращает функцию остановки. */
export function startSync(onRejected: (message: string) => void): () => void {
  rejectedHandler = onRejected;
  /** kick — если в очереди есть правки, пробует syncNow; ошибки глотает, повтор будет по таймеру. */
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

/** entryDate — день, к которому относится черновик записи. Нужен, чтобы патчить кэш нужного дня при правке журнала. */
function entryDate(body: EntryDraft): string {
  return body.consumed_date;
}

/** api — все вызовы бэкенда AnemoBook. GET часто идут через cached, правки журнала — через mutate с офлайн-очередью. */
export const api = {
  /** me — есть ли вход и кто сейчас в сессии. */
  me: () => request<AuthState>("/api/auth/me", { timeoutMs: GET_TIMEOUT_MS }),
  /** login — вход по логину и паролю, ставит cookie сессии. */
  login: (username: string, password: string) => request<AuthState>("/api/auth/login", json("POST", { username, password })),
  /** logout — выход из аккаунта. */
  logout: () => request<AuthState>("/api/auth/logout", { method: "POST" }),
  /** dashboard — день журнала: записи, HP, вода и цели; в офлайне берётся из кэша. */
  dashboard: (date: string) => cached<Dashboard>(`/api/dashboard/today?date=${date}`),
  /** history — точки аналитики за 7 или 30 дней. */
  history: (days: 7 | 30) => cached<History>(`/api/analytics/history?days=${days}`),
  /** month — калории по дням месяца для календаря аналитики. */
  month: (month: string) => cached<Month>(`/api/analytics/month?month=${month}`),
  /** settings — текущие цели и нормы питания. */
  settings: () => cached<Settings>("/api/settings"),
  /** importJson — импорт записей из JSON-файла или вставки. */
  importJson: (text: string) => request<ImportResult>("/api/entries/import", { method: "POST", body: text }),
  /** createEntry — добавляет запись журнала; в офлайне кладёт её в кэш дня и очередь. */
  createEntry: (draft: EntryDraft) => {
    const body = { ...draft, client_id: draft.client_id ?? newId() };
    return mutate<Entry>({ method: "POST", path: "/api/entries", body, label: body.item_name }, () => {
      const entry = offlineEntry(body, body.client_id);
      patchDay(entryDate(body), isDevMode(), (entries, water) => [[...entries, entry], water]);
      return entry;
    });
  },
  /** updateEntry — сохраняет правку записи; для ещё не отправленной офлайн-записи переписывает очередь. */
  updateEntry: (id: string, body: EntryDraft): Promise<Entry> => {
    /** replace — подменяет запись в кэше дня, чтобы правка сразу была видна в журнале. */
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
  /** deleteEntry — удаляет запись; если date известен, сразу убирает её из кэша дня. */
  deleteEntry: (id: string, date?: string, name = "запись"): Promise<void> => {
    /** drop — убирает запись из кэша дня, если дата известна, пока удаление ждёт подтверждения или очереди. */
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
  /** water — меняет ручную гидратацию дня на delta_ml и обновляет кэш дашборда. */
  water: async (date: string, delta_ml: number) => {
    const day = await mutate<Dashboard>({ method: "POST", path: "/api/water", body: { date, delta_ml }, label: `вода ${delta_ml > 0 ? "+" : ""}${delta_ml} мл` }, () => {
      const patched = patchDay(date, isDevMode(), (entries, water) => [entries, water + delta_ml]);
      if (!patched) throw new NetworkError();
      return patched;
    });
    writeCache(`/api/dashboard/today?date=${date}`, isDevMode(), day);
    return day;
  },
  /** weights — все замеры веса для вкладки «Вес». */
  weights: () => cached<{ weights: Weight[] }>("/api/weights"),
  /** putWeight — пишет или обновляет вес за дату и патчит кэш списка. */
  putWeight: (date: string, weight_kg: number) =>
    mutate<Weight>({ method: "PUT", path: `/api/weights/${date}`, body: { weight_kg }, label: `вес ${weight_kg} кг` }, () => {
      patchWeights(isDevMode(), (weights) => [...weights.filter((item) => item.date !== date), { date, weight_kg }].sort((a, b) => a.date.localeCompare(b.date)));
      return { date, weight_kg };
    }),
  /** deleteWeight — удаляет замер за дату и убирает его из кэша. */
  deleteWeight: (date: string) =>
    mutate<void>({ method: "DELETE", path: `/api/weights/${date}`, label: `удаление веса за ${date}` }, () =>
      patchWeights(isDevMode(), (weights) => weights.filter((item) => item.date !== date)),
    ),
  /** presets — блюда меню. Путь и ключ ответа остаются presets, чтобы старые копии читались. */
  presets: () => cached<{ presets: Preset[] }>("/api/presets"),
  /** chatHistory — переписка с Gemini и флаг, настроен ли ключ. */
  chatHistory: () => request<{ configured: boolean; messages: ChatMessage[] }>("/api/chat"),
  /** chatSend — отправляет текст или фото в чат, сервер может сразу записать еду в журнал. */
  chatSend: (body: ChatSend) => request<{ messages: ChatMessage[]; added: number }>("/api/chat", json("POST", body)),
  /** chatClear — очищает историю чата, записи журнала не трогает. */
  chatClear: () => request<void>("/api/chat", { method: "DELETE" }),
  /** journalFoods — продукты из журнала для экрана продуктов. */
  journalFoods: () => cached<{ items: JournalFood[] }>("/api/presets/from-journal"),
  /** createPreset — сохраняет новое блюдо меню. */
  createPreset: (body: PresetDraft) => request<Preset>("/api/presets", json("POST", body)),
  /** updatePreset — обновляет существующее блюдо меню. */
  updatePreset: (id: number, body: PresetDraft) => request<Preset>(`/api/presets/${id}`, json("PUT", body)),
  /** deletePreset — удаляет блюдо меню. */
  deletePreset: (id: number) => request<void>(`/api/presets/${id}`, { method: "DELETE" }),
  /** applyPreset — добавляет блюдо меню в журнал за дату; в офлайне собирает запись из кэша меню. */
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
  /** backupNow — ручной бэкап резервной базы, GitHub и Drive. */
  backupNow: () => request<SyncAction>("/api/sync/now", { method: "POST" }),
  /** restoreAll — восстановление из резервной базы на сервере. */
  restoreAll: () => request<SyncAction>("/api/sync/restore-all", { method: "POST" }),
  /** restoreDrive — восстановление из папки бэкапов Google Drive. */
  restoreDrive: () => request<SyncAction>("/api/sync/restore-drive", { method: "POST" }),
  /** restoreGithub — восстановление из закрытого репозитория GitHub. */
  restoreGithub: () => request<SyncAction>("/api/sync/restore-github", { method: "POST" }),
  /** exportFull — полная копия базы одним JSON. */
  exportFull: () => request<unknown>("/api/sync/export"),
  /** restoreFile — восстановление из скачанного JSON полной копии. */
  restoreFile: (text: string) => request<SyncAction>("/api/sync/restore-file", { method: "POST", body: text }),
  /** syncInbox — ручная проверка входящих документов Gemini на Google Drive. */
  syncInbox: () => request<SyncAction>("/api/sync/inbox", { method: "POST" }),
  /** logs — страница журнала событий приложения, Gemini или прокси. */
  logs: (source: LogSource, errorsOnly: boolean, before?: number) =>
    request<LogPage>(`/api/logs?source=${source}&errors_only=${errorsOnly}${before ? `&before=${before}` : ""}`),
  /** logsClear — очищает журнал выбранного источника. */
  logsClear: (source: LogSource) => request<void>(`/api/logs?source=${source}`, { method: "DELETE" }),
  /** logsCheck — проверка связи с Gemini/прокси и запись результата в журнал. */
  logsCheck: () => request<ConnectionCheck>("/api/logs/check", { method: "POST" }),
  /** network — текущий режим прокси и какие внешние сервисы настроены. */
  network: () => request<NetworkState>("/api/system/network", { timeoutMs: GET_TIMEOUT_MS }),
  /** setProxy — включает или выключает выход к Gemini и Telegram через Vercel. */
  setProxy: (use_proxy: boolean) => request<NetworkState>("/api/system/network", json("PUT", { use_proxy })),
  /** checkServices — проверяет внешние сервисы (Gemini, прокси, Telegram, Drive, GitHub, иконки). */
  checkServices: () => request<ServicesCheck>("/api/system/check", { method: "POST" }),
  /** telegramReport — просит бота отправить отчёт за вчера. */
  telegramReport: () => request<{ sent: number }>("/api/system/telegram/report", { method: "POST" }),
  /** health — жив ли сервер и сколько он уже работает. */
  health: () => request<ServerHealth>("/api/health", { timeoutMs: HEALTH_TIMEOUT_MS }),
  /** products — каталог продуктов с фото и алиасами. */
  products: () => request<{ products: Product[] }>("/api/products"),
  /** productPhotoUpload — своё JPEG-фото продукта в base64. */
  productPhotoUpload: (name: string, photo: PhotoUpload) => request<unknown>(`/api/products/image?name=${encodeURIComponent(name)}`, json("PUT", photo)),
  /** productPhotoDelete — убирает картинку продукта. */
  productPhotoDelete: (name: string) => request<void>(`/api/products/image?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  /** productPhotoSearch — просит сервер подобрать иконку продукта через Gemini. */
  productPhotoSearch: (name: string) => request<{ found: boolean }>(`/api/products/image/search?name=${encodeURIComponent(name)}`, { method: "POST" }),
  /** productsMerge — объединяет дубли каталога в целевой продукт. */
  productsMerge: (target_id: number, source_ids: number[]) =>
    request<{ name: string; merged: number; days: number }>("/api/products/merge", json("POST", { target_id, source_ids })),
  /** productRename — новое имя продукта, записи журнала обновляются следом. */
  productRename: (id: number, name: string) => request<{ name: string; days: number }>(`/api/products/${id}`, json("PATCH", { name })),
  /** syncStatus — состояние бэкапов, Drive, GitHub и последних операций. */
  syncStatus: () => request<SyncStatus>("/api/sync/status"),
  /** devReset — пересоздаёт тестовые данные DEV-режима. */
  devReset: () => request<SyncAction>("/api/dev/reset", { method: "POST" }),
};

/** messageOf — текст ошибки для тоста: берёт message у Error, иначе запасную фразу. */
export function messageOf(reason: unknown, fallback: string): string {
  return reason instanceof Error ? reason.message : fallback;
}
