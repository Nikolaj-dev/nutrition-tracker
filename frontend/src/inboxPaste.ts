import type { Entry, EntryType } from "./types";

const ID_RE = /^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d+)?$/;

export function parsePastedEntries(text: string): Entry[] {
  const objects = extractObjects(text);
  const entries: Entry[] = [];
  const seen = new Map<string, number>();
  objects.forEach((raw, index) => {
    const position = index + 1;
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error(`Не удалось разобрать: ${position}: запись должна быть объектом`);
    }
    const record = raw as Record<string, unknown>;
    const id = requiredString(record.id, position, "id");
    if (!ID_RE.test(id)) throw new Error(`Не удалось разобрать: ${position}: id должен быть вида YYYY-MM-DD_HH-MM-SS_N`);
    const previous = seen.get(id);
    if (previous) throw new Error(`Не удалось разобрать: ${position}: id ${id} повторяет запись ${previous}`);
    seen.set(id, position);
    const recordedAt = requiredString(record.recorded_at, position, "recorded_at");
    const entryType = record.entry_type;
    if (entryType !== "food" && entryType !== "drink") {
      throw new Error(`Не удалось разобрать: ${position}: entry_type должен быть food или drink`);
    }
    const itemName = requiredString(record.item_name, position, "item_name").trim();
    if (!itemName) throw new Error(`Не удалось разобрать: ${position}: название не может быть пустым`);
    const consumed = typeof record.consumed_date === "string" && record.consumed_date ? record.consumed_date.slice(0, 10) : dateInZone(recordedAt);
    entries.push({
      id,
      recorded_at: recordedAt,
      consumed_date: consumed,
      entry_type: entryType as EntryType,
      item_name: itemName,
      amount_text: typeof record.amount_text === "string" ? record.amount_text : "",
      grams_est: numberField(record.grams_est, position, "grams_est"),
      calories: numberField(record.calories, position, "calories"),
      protein: numberField(record.protein, position, "protein"),
      fat: numberField(record.fat, position, "fat"),
      carbs: numberField(record.carbs, position, "carbs"),
      photo_file_id: null,
    });
  });
  return entries;
}

function extractObjects(text: string): unknown[] {
  const stripped = text.trim();
  if (!stripped) throw new Error("Вставьте JSON");
  try {
    const parsed = JSON.parse(stripped) as unknown;
    if (Array.isArray(parsed)) return limit(parsed);
    if (parsed && typeof parsed === "object") return [parsed];
    throw new Error("JSON должен быть объектом или списком объектов");
  } catch (reason) {
    if (reason instanceof Error && reason.message.startsWith("JSON")) throw reason;
    if (reason instanceof Error && reason.message.startsWith("За один раз")) throw reason;
  }
  const found: unknown[] = [];
  let index = 0;
  while (index < stripped.length) {
    const start = stripped.indexOf("{", index);
    if (start < 0) break;
    const end = matchingBrace(stripped, start);
    if (end < 0) {
      index = start + 1;
      continue;
    }
    try {
      const value = JSON.parse(stripped.slice(start, end + 1)) as unknown;
      if (value && typeof value === "object" && !Array.isArray(value)) found.push(value);
      index = end + 1;
    } catch {
      index = start + 1;
    }
  }
  if (!found.length) throw new Error("В тексте нет JSON-объектов");
  return limit(found);
}

function limit(items: unknown[]): unknown[] {
  if (items.length > 100) throw new Error("За один раз можно записать не больше 100 записей");
  return items;
}

function matchingBrace(text: string, start: number): number {
  let depth = 0;
  let quote = false;
  let escaped = false;
  for (let index = start; index < text.length; index += 1) {
    const char = text[index];
    if (quote) {
      if (escaped) escaped = false;
      else if (char === "\\") escaped = true;
      else if (char === '"') quote = false;
      continue;
    }
    if (char === '"') quote = true;
    else if (char === "{") depth += 1;
    else if (char === "}") {
      depth -= 1;
      if (depth === 0) return index;
    }
  }
  return -1;
}

function requiredString(value: unknown, position: number, field: string): string {
  if (typeof value !== "string" || !value.trim()) throw new Error(`Не удалось разобрать: ${position}: ${field} обязателен`);
  return value;
}

function numberField(value: unknown, position: number, field: string): number {
  const parsed = typeof value === "number" ? value : typeof value === "string" && value.trim() ? Number(value) : 0;
  if (!Number.isFinite(parsed) || parsed < 0) throw new Error(`Не удалось разобрать: ${position}: ${field} должен быть нулём или больше`);
  return parsed;
}

function dateInZone(recordedAt: string): string {
  const parsed = new Date(recordedAt);
  if (Number.isNaN(parsed.getTime())) throw new Error("Не удалось разобрать дату recorded_at");
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Qyzylorda" }).format(parsed);
}
