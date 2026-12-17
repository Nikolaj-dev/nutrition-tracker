import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Plus, RefreshCw, Trash2, X } from "lucide-react";
import { FoodThumb } from "./FoodThumb";
import { useData } from "../dev/DevMode";
import { formatDayLabel, formatNumber, formatTime, macrosLabel, shiftDate, todayKey } from "../format";
import type { Dashboard, EntryType } from "../types";
import { DeficitRing } from "./DeficitRing";
import { QuickEntry } from "./QuickEntry";

type Draft = {
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: string;
  calories: string;
  protein: string;
  fat: string;
  carbs: string;
};

const emptyDraft: Draft = {
  entry_type: "food",
  item_name: "",
  amount_text: "",
  grams_est: "",
  calories: "",
  protein: "",
  fat: "",
  carbs: "",
};

function asNumber(value: string): number {
  if (!value.trim()) return 0;
  const parsed = Number(value.replace(",", "."));
  if (!Number.isFinite(parsed) || parsed < 0) throw new Error("Числа должны быть нулём или больше");
  return parsed;
}

export function TodayView() {
  const [date, setDate] = useState(todayKey);
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [syncNote, setSyncNote] = useState("");
  const [editor, setEditor] = useState(false);
  const [pasteOpen, setPasteOpen] = useState(false);
  const [paste, setPaste] = useState("");
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [saving, setSaving] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const requestId = useRef(0);
  const api = useData();
  const apiRef = useRef(api);
  apiRef.current = api;

  async function load(selected = date) {
    const id = ++requestId.current;
    setLoading(true);
    setError("");
    try {
      const dashboard = await apiRef.current.getDashboard(selected);
      if (id === requestId.current) setData(dashboard);
    } catch (reason) {
      if (id === requestId.current) {
        setError(reason instanceof Error ? reason.message : "Не удалось загрузить день");
      }
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  useEffect(() => {
    void load(date);
  }, [api, date]);

  async function onSync() {
    setSyncing(true);
    setSyncNote("");
    try {
      const result = await api.syncNow();
      setSyncNote(result.details);
      await load(date);
    } catch (reason) {
      setSyncNote(reason instanceof Error ? reason.message : "Синхронизация не выполнена");
    } finally {
      setSyncing(false);
    }
  }

  async function onCreate() {
    setSaving(true);
    setError("");
    try {
      if (!draft.item_name.trim()) throw new Error("Введите название");
      await api.createEntry({
        consumed_date: date,
        entry_type: draft.entry_type,
        item_name: draft.item_name.trim(),
        amount_text: draft.amount_text.trim(),
        grams_est: asNumber(draft.grams_est),
        calories: asNumber(draft.calories),
        protein: asNumber(draft.protein),
        fat: asNumber(draft.fat),
        carbs: asNumber(draft.carbs),
      });
      setEditor(false);
      setDraft(emptyDraft);
      await load(date);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить запись");
    } finally {
      setSaving(false);
    }
  }

  async function onImport() {
    setSaving(true);
    setError("");
    try {
      const result = await apiRef.current.importEntries(paste);
      setPasteOpen(false);
      setPaste("");
      setSyncNote(result.details);
      await load(date);
      if (result.status !== "success") setError(result.details);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось записать JSON");
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(id: string) {
    setError("");
    try {
      await api.deleteEntry(id);
      setPendingDelete(null);
      await load(date);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось удалить запись");
    }
  }

  return (
    <section className="space-y-4">
      <header className="flex items-center gap-2">
        <button type="button" aria-label="Предыдущий день" onClick={() => setDate(shiftDate(date, -1))} className="grid h-11 w-11 place-items-center rounded-2xl border border-white/10 bg-slate-900/80">
          <ChevronLeft size={20} />
        </button>
        <div className="min-w-0 flex-1 text-center">
          <div className="truncate text-lg font-semibold">{formatDayLabel(date)}</div>
        </div>
        <button type="button" aria-label="Следующий день" onClick={() => setDate(shiftDate(date, 1))} className="grid h-11 w-11 place-items-center rounded-2xl border border-white/10 bg-slate-900/80">
          <ChevronRight size={20} />
        </button>
        <button type="button" aria-label="Синхронизировать" onClick={() => void onSync()} className="grid h-11 w-11 place-items-center rounded-2xl border border-white/10 bg-slate-900/80 text-water">
          <RefreshCw size={18} className={syncing ? "animate-spin" : ""} />
        </button>
      </header>

      {syncNote && <p className="rounded-2xl border border-white/10 bg-slate-900/80 px-3 py-2 text-sm text-slate-300">{syncNote}</p>}
      {error && <p className="rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm text-red-200">{error}</p>}

      <div className="rounded-3xl border border-white/10 bg-slate-900/80 p-4 backdrop-blur-md">
        {loading || !data ? (
          <div className="grid h-64 place-items-center text-slate-400">Загрузка</div>
        ) : (
          <>
            <DeficitRing eaten={data.eaten_calories} target={data.targets.daily_calorie_target} remaining={data.remaining_calories} zone={data.zone} />
            <p className="mt-2 text-center text-sm text-slate-300">
              Съедено {formatNumber(data.eaten_calories, 0)} / {formatNumber(data.targets.daily_calorie_target, 0)} ккал
            </p>
          </>
        )}
      </div>

      {data && (
        <div className="grid grid-cols-4 gap-2">
          <Macro label="Белки" value={`${formatNumber(data.protein)} г`} />
          <Macro label="Жиры" value={`${formatNumber(data.fat)} г`} />
          <Macro label="Углеводы" value={`${formatNumber(data.carbs)} г`} />
          <div className="rounded-2xl border border-white/10 bg-slate-900/80 p-2">
            <div className="text-[11px] text-water">Вода, мл</div>
            <div className="mt-1 text-sm font-semibold">{formatNumber(data.liquid_ml, 0)}</div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10">
              <div className="h-full bg-water" style={{ width: `${Math.min(data.liquid_percent, 100)}%` }} />
            </div>
          </div>
        </div>
      )}

      <QuickEntry onSaved={() => load(date)} />

      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Приёмы пищи</h2>
        <div className="flex gap-2">
          <button type="button" onClick={() => setPasteOpen(true)} className="min-h-11 rounded-2xl border border-white/10 bg-slate-900/80 px-3 text-sm font-semibold">
            Вставить JSON
          </button>
          <button type="button" onClick={() => setEditor(true)} className="inline-flex min-h-11 items-center gap-1 rounded-2xl bg-deficit px-3 text-sm font-semibold text-ink">
            <Plus size={16} /> Добавить
          </button>
        </div>
      </div>

      <div className="space-y-2">
        {data && data.entries.length === 0 && <p className="rounded-2xl border border-dashed border-white/15 px-4 py-6 text-center text-sm text-slate-400">Пока пусто. Вставьте JSON из чата или добавьте запись вручную.</p>}
        {data?.entries.map((entry) => (
          <article key={entry.id} className="rounded-2xl border border-white/10 bg-slate-900/80 p-3 backdrop-blur-md">
            <div className="flex items-start gap-3">
              <FoodThumb fileId={entry.photo_file_id} imageUrl={entry.image_url} name={entry.item_name} entryType={entry.entry_type} />
              <div className="min-w-0 flex-1">
                <div className="text-xs text-slate-400">{formatTime(entry.recorded_at)}</div>
                <div className="truncate font-semibold">{entry.item_name}</div>
                {entry.amount_text && <div className="text-sm text-slate-400">{entry.amount_text}</div>}
                <div className="text-xs text-slate-300">{macrosLabel(entry.protein, entry.fat, entry.carbs)}</div>
              </div>
              <div className="shrink-0 whitespace-nowrap pt-0.5 text-sm font-bold">{formatNumber(entry.calories, 0)} ккал</div>
            </div>
            <div className="mt-2 flex justify-end">
              {pendingDelete === entry.id ? (
                <div className="flex gap-2">
                  <button type="button" onClick={() => setPendingDelete(null)} className="min-h-10 rounded-xl px-3 text-sm text-slate-300">Отмена</button>
                  <button type="button" onClick={() => void onDelete(entry.id)} className="min-h-10 rounded-xl bg-over px-3 text-sm font-semibold text-white">Удалить</button>
                </div>
              ) : (
                <button type="button" aria-label="Удалить запись" onClick={() => setPendingDelete(entry.id)} className="grid h-10 w-10 place-items-center rounded-xl text-slate-400">
                  <Trash2 size={16} />
                </button>
              )}
            </div>
          </article>
        ))}
      </div>

      {pasteOpen && (
        <div className="fixed inset-0 z-30 grid place-items-end bg-black/60 p-3 sm:place-items-center">
          <div className="max-h-[90dvh] w-full max-w-md overflow-auto rounded-3xl border border-white/10 bg-ink p-4">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-lg font-semibold">Вставить JSON</h3>
              <button type="button" aria-label="Закрыть" onClick={() => setPasteOpen(false)} className="grid h-10 w-10 place-items-center rounded-xl">
                <X size={18} />
              </button>
            </div>
            <p className="mb-3 text-sm text-slate-400">Вставьте один или несколько JSON из чата, вместе с заголовками. Пустое photo можно оставить: карточка нарисуется сама.</p>
            {error && <p className="mb-3 rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm text-red-200">{error}</p>}
            <textarea
              value={paste}
              onChange={(event) => setPaste(event.target.value)}
              placeholder={'{\n  "id": "2026-12-17_19-02-00_1",\n  "recorded_at": "2026-12-17T19:02:00+05:00",\n  "entry_type": "drink",\n  "item_name": "Кофе",\n  "amount_text": "~400 мл",\n  "grams_est": 400,\n  "calories": 8,\n  "protein": 0.4,\n  "fat": 0,\n  "carbs": 0.8,\n  "photo": ""\n}'}
              className="min-h-64 w-full rounded-2xl border border-white/10 bg-white/5 px-3 py-2 font-mono text-xs outline-none focus:border-deficit"
            />
            <button type="button" disabled={saving || !paste.trim()} onClick={() => void onImport()} className="mt-4 min-h-12 w-full rounded-2xl bg-deficit font-semibold text-ink disabled:opacity-60">
              {saving ? "Записываю" : "Записать"}
            </button>
          </div>
        </div>
      )}

      {editor && (
        <div className="fixed inset-0 z-30 grid place-items-end bg-black/60 p-3 sm:place-items-center">
          <div className="max-h-[90dvh] w-full max-w-md overflow-auto rounded-3xl border border-white/10 bg-ink p-4">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-lg font-semibold">Новая запись</h3>
              <button type="button" aria-label="Закрыть" onClick={() => setEditor(false)} className="grid h-10 w-10 place-items-center rounded-xl">
                <X size={18} />
              </button>
            </div>
            <div className="mb-3 grid grid-cols-2 gap-2">
              {(["food", "drink"] as EntryType[]).map((type) => (
                <button key={type} type="button" onClick={() => setDraft({ ...draft, entry_type: type })} className={`min-h-11 rounded-2xl border ${draft.entry_type === type ? "border-deficit bg-deficit/15 text-white" : "border-white/10 text-slate-300"}`}>
                  {type === "food" ? "Еда" : "Напиток"}
                </button>
              ))}
            </div>
            <div className="space-y-2">
              <Field label="Название" value={draft.item_name} onChange={(value) => setDraft({ ...draft, item_name: value })} />
              <Field label="Порция" value={draft.amount_text} onChange={(value) => setDraft({ ...draft, amount_text: value })} placeholder={draft.entry_type === "drink" ? "~250 мл" : "~150 г"} />
              <div className="grid grid-cols-2 gap-2">
                <Field label="Граммы / мл" value={draft.grams_est} onChange={(value) => setDraft({ ...draft, grams_est: value })} inputMode="decimal" />
                <Field label="Ккал" value={draft.calories} onChange={(value) => setDraft({ ...draft, calories: value })} inputMode="decimal" />
                <Field label="Белки" value={draft.protein} onChange={(value) => setDraft({ ...draft, protein: value })} inputMode="decimal" />
                <Field label="Жиры" value={draft.fat} onChange={(value) => setDraft({ ...draft, fat: value })} inputMode="decimal" />
                <Field label="Углеводы" value={draft.carbs} onChange={(value) => setDraft({ ...draft, carbs: value })} inputMode="decimal" />
              </div>
            </div>
            <button type="button" disabled={saving} onClick={() => void onCreate()} className="mt-4 min-h-12 w-full rounded-2xl bg-deficit font-semibold text-ink disabled:opacity-60">
              {saving ? "Сохраняю" : "Сохранить"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function Macro({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-slate-900/80 p-2">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className="mt-1 text-sm font-semibold">{value}</div>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  placeholder,
  inputMode,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  inputMode?: "decimal" | "text";
}) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-400">{label}</span>
      <input
        value={value}
        placeholder={placeholder}
        inputMode={inputMode ?? "text"}
        onChange={(event) => onChange(event.target.value)}
        className="min-h-12 w-full rounded-2xl border border-white/10 bg-white/5 px-3 outline-none focus:border-deficit"
      />
    </label>
  );
}
