import type { Dashboard, Entry, EntryDraft, Weight } from "./types";

/**
 * Офлайн: ответы GET хранятся в localStorage и показываются без сервера.
 * Правки журнала ждут в очереди и уходят по порядку, когда связь вернётся.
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

/** NetworkError — сервер не ответил вовсе (сеть, таймаут, 502–504). Отличает обрыв связи от ответа с ошибкой 4xx/5xx. */
export class NetworkError extends Error {
  /** constructor — текст всегда «Сервер недоступен», чтобы UI показал одну понятную причину. */
  constructor() {
    super("Сервер недоступен");
  }
}

let offline = false;

/** networkState — текущий режим: нет связи и сколько правок ждут в очереди. Баннер и экран сервера читают это состояние. */
export function networkState(): NetworkState {
  return { offline, pending: outbox().length };
}

/** syncTimes — ISO-время последней досылки очереди и последнего ответа сервера; null, если ещё не было. */
export function syncTimes(): { lastSync: string | null; lastOnline: string | null } {
  return { lastSync: localStorage.getItem(LAST_SYNC_KEY), lastOnline: localStorage.getItem(LAST_ONLINE_KEY) };
}

/** setOffline — переключает флаг «нет связи» и при возврате в сеть записывает время последней связи. При том же значении ничего не шлёт. */
export function setOffline(next: boolean): void {
  if (!next) localStorage.setItem(LAST_ONLINE_KEY, new Date().toISOString());
  if (offline === next) return;
  offline = next;
  announce();
}

/** announce — рассылает NETWORK_EVENT с текущим networkState, чтобы баннер и настройки обновились. */
export function announce(): void {
  window.dispatchEvent(new CustomEvent<NetworkState>(NETWORK_EVENT, { detail: networkState() }));
}

/** cacheKey — ключ localStorage для GET-пути; в DEV добавляет префикс, чтобы не смешивать тестовые данные. */
function cacheKey(path: string, dev: boolean): string {
  return `${CACHE_PREFIX}${dev ? "dev:" : ""}${path}`;
}

/** readCache — последний сохранённый ответ GET, если сервер недоступен. Битый JSON считается отсутствием кэша. */
export function readCache<T>(path: string, dev: boolean): T | null {
  try {
    const cachedJson = localStorage.getItem(cacheKey(path, dev));
    return cachedJson ? (JSON.parse(cachedJson) as T) : null;
  } catch {
    return null;
  }
}

/** writeCache — кладёт ответ GET в localStorage и держит не больше CACHE_LIMIT ключей, выкидывая самые старые. */
export function writeCache(path: string, dev: boolean, data: unknown): void {
  const storageKey = cacheKey(path, dev);
  try {
    localStorage.setItem(storageKey, JSON.stringify(data));
    const index = (JSON.parse(localStorage.getItem(CACHE_INDEX) ?? "[]") as string[]).filter((item) => item !== storageKey);
    index.push(storageKey);
    for (const old of index.splice(0, Math.max(0, index.length - CACHE_LIMIT))) localStorage.removeItem(old);
    localStorage.setItem(CACHE_INDEX, JSON.stringify(index));
  } catch {
    // Storage full: the app keeps working online, just without this answer cached.
  }
}

/** outbox — очередь неотправленных правок журнала из localStorage. При ошибке разбора возвращает пустой список. */
export function outbox(): Op[] {
  try {
    return JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? "[]") as Op[];
  } catch {
    return [];
  }
}

/** saveOutbox — записывает очередь и сразу сообщает UI через announce, что число ожидающих изменилось. */
function saveOutbox(ops: Op[]): void {
  localStorage.setItem(OUTBOX_KEY, JSON.stringify(ops));
  announce();
}

/** enqueue — ставит правку в конец очереди и выдаёт ей новый id. Порядок отправки потом совпадает с порядком постановки. */
export function enqueue(op: Omit<Op, "id">): void {
  saveOutbox([...outbox(), { ...op, id: newId() }]);
}

/** newId — уникальный client_id для офлайн-записи и операции очереди. Берёт crypto.randomUUID, иначе собирает из времени и случайности. */
export function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** isOfflineEntry — id ещё не ушёл на сервер и начинается с «offline-». Правки таких записей меняют очередь, а не PUT/DELETE. */
export function isOfflineEntry(id: string): boolean {
  return id.startsWith(OFFLINE_ID);
}

/** dashboardPath — путь кэша дня журнала, тот же что у GET /api/dashboard/today. */
function dashboardPath(date: string): string {
  return `/api/dashboard/today?date=${date}`;
}

/** defaultWater — сколько мл идёт в гидратацию у офлайн-записи. Для напитка без water_ml берёт объём минус БЖУ и клетчатку. */
function defaultWater(draft: EntryDraft): number {
  if (draft.water_ml != null) return draft.water_ml;
  if (draft.entry_type !== "drink") return 0;
  return Math.max(0, draft.grams_est - (draft.protein + draft.fat + draft.carbs + draft.fiber));
}

/** offlineEntry — локальная запись журнала с id «offline-…», пока сервер её ещё не принял. */
export function offlineEntry(draft: EntryDraft, clientId: string): Entry {
  return { ...draft, id: `${OFFLINE_ID}${clientId}`, water_ml: defaultWater(draft) };
}

/** recount — пересчитывает итоги дня (HP, БЖУ, воду) после локальной правки списка записей, как это делает сервер. */
function recount(day: Dashboard, entries: Entry[], waterExtra: number): Dashboard {
  /** sumBy — сумма выбранного поля по записям дня, чтобы офлайн пересчитать итог без сервера. */
  const sumBy = (pick: (entry: Entry) => number) => entries.reduce((total, entry) => total + pick(entry), 0);
  const eaten = sumBy((entry) => entry.calories);
  const drinks = sumBy((entry) => entry.water_ml ?? 0);
  const target = day.targets.daily_calorie_target;
  const liquid = drinks + waterExtra;
  return {
    ...day,
    entries: [...entries].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at)),
    eaten_calories: eaten,
    calories_dev: sumBy((entry) => entry.calories_dev),
    protein: sumBy((entry) => entry.protein),
    fat: sumBy((entry) => entry.fat),
    carbs: sumBy((entry) => entry.carbs),
    fiber: sumBy((entry) => entry.fiber),
    remaining_calories: target - eaten,
    percent: target > 0 ? Math.round((eaten / target) * 100) : 0,
    in_norm: eaten >= day.targets.calorie_corridor_min && eaten <= target,
    drinks_ml: drinks,
    water_extra_ml: waterExtra,
    liquid_ml: liquid,
    liquid_percent: day.targets.daily_water_target_ml > 0 ? Math.round((liquid / day.targets.daily_water_target_ml) * 100) : 0,
  };
}

/** patchDay — сразу показывает правку в кэше дня журнала и возвращает новый день, если он был сохранён. */
export function patchDay(date: string, dev: boolean, change: (entries: Entry[], water: number) => [Entry[], number]): Dashboard | null {
  const day = readCache<Dashboard>(dashboardPath(date), dev);
  if (!day) return null;
  const [entries, water] = change(day.entries, day.water_extra_ml);
  const patchedDay = recount(day, entries, Math.max(0, water));
  writeCache(dashboardPath(date), dev, patchedDay);
  return patchedDay;
}

/** patchWeights — обновляет кэш списка замеров веса, чтобы график сразу показал локальную правку. */
export function patchWeights(dev: boolean, change: (weights: Weight[]) => Weight[]): void {
  const cached = readCache<{ weights: Weight[] }>("/api/weights", dev);
  if (cached) writeCache("/api/weights", dev, { weights: change(cached.weights) });
}

/** rewriteQueuedCreate — для записи, которая ещё только в очереди, правит или выкидывает исходный POST вместо новых PUT/DELETE. */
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

/** flush — досылает очередь по порядку; при обрыве сети останавливается, отклонённые сервером правки убирает и вызывает onRejected. */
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
