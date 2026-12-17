import { useEffect, useState } from "react";
import { useData } from "../dev/DevMode";
import { formatStamp, syncTypeLabel } from "../format";
import type { Settings, SyncStatus } from "../types";

type Form = {
  current_weight_kg: string;
  daily_calorie_target: string;
  maintenance_calories: string;
  daily_water_target_ml: string;
};

export function SystemView() {
  const [form, setForm] = useState<Form | null>(null);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [confirmRestore, setConfirmRestore] = useState(false);
  const api = useData();

  async function load() {
    setError("");
    try {
      const [settings, syncStatus] = await Promise.all([api.getSettings(), api.getSyncStatus()]);
      setForm(toForm(settings));
      setStatus(syncStatus);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить настройки");
    }
  }

  useEffect(() => {
    void load();
  }, [api]);

  async function save() {
    if (!form) return;
    setBusy("save");
    setError("");
    setMessage("");
    try {
      const current_weight_kg = Number(form.current_weight_kg.replace(",", "."));
      const daily_calorie_target = Number(form.daily_calorie_target.replace(",", "."));
      const maintenance_calories = Number(form.maintenance_calories.replace(",", "."));
      const daily_water_target_ml = Number(form.daily_water_target_ml.replace(",", "."));
      if (![current_weight_kg, daily_calorie_target, maintenance_calories, daily_water_target_ml].every(Number.isFinite)) {
        throw new Error("Введите числа в полях целей");
      }
      const saved = await api.patchSettings({
        current_weight_kg,
        daily_calorie_target,
        maintenance_calories,
        daily_water_target_ml,
      });
      setForm(toForm(saved));
      setMessage("Цели сохранены");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить");
    } finally {
      setBusy("");
    }
  }

  async function runSync() {
    setBusy("sync");
    setError("");
    setMessage("");
    try {
      const result = await api.syncNow();
      setMessage(result.details);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Синхронизация не выполнена");
    } finally {
      setBusy("");
    }
  }

  async function runRestore() {
    setBusy("restore");
    setConfirmRestore(false);
    setError("");
    setMessage("");
    try {
      const result = await api.restoreAll();
      setMessage(result.details);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Восстановление не выполнено");
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-extrabold">Система и цели</h1>
      {error && <p className="rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm">{error}</p>}
      {message && <p className="rounded-2xl border border-white/10 bg-slate-900/80 px-3 py-2 text-sm text-slate-300">{message}</p>}

      <form
        className="space-y-3 rounded-3xl border border-white/10 bg-slate-900/80 p-4 backdrop-blur-md"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <Field label="Текущий вес, кг" value={form?.current_weight_kg ?? ""} onChange={(value) => setForm((prev) => prev && { ...prev, current_weight_kg: value })} />
        <Field label="Лимит калорий" value={form?.daily_calorie_target ?? ""} onChange={(value) => setForm((prev) => prev && { ...prev, daily_calorie_target: value })} />
        <Field label="Поддержание, ккал" value={form?.maintenance_calories ?? ""} onChange={(value) => setForm((prev) => prev && { ...prev, maintenance_calories: value })} />
        <Field label="Норма воды, мл" value={form?.daily_water_target_ml ?? ""} onChange={(value) => setForm((prev) => prev && { ...prev, daily_water_target_ml: value })} />
        <button type="submit" disabled={!form || busy === "save"} className="min-h-12 w-full rounded-2xl bg-deficit font-semibold text-ink disabled:opacity-60">
          Сохранить цели
        </button>
      </form>

      <article className="space-y-3 rounded-3xl border border-white/10 bg-slate-900/80 p-4 backdrop-blur-md">
        <h2 className="font-semibold">Google Диск</h2>
        <p className="text-sm text-slate-300">Записей в базе: {status?.entries_count ?? "—"}</p>
        <p className="text-sm text-slate-400">
          Последний бэкап: {status?.last_backup_at ? formatStamp(status.last_backup_at) : "ещё не было"}{" "}
          {status?.last_backup_status === "error" ? "· ошибка" : ""}
        </p>
        <p className="text-sm text-slate-400">
          Последняя синхронизация: {status?.last_sync_at ? formatStamp(status.last_sync_at) : "ещё не было"}{" "}
          {status?.last_sync_status === "error" ? "· ошибка" : ""}
        </p>
        <button type="button" disabled={busy !== ""} onClick={() => void runSync()} className="min-h-12 w-full rounded-2xl border border-water/40 text-water disabled:opacity-60">
          {busy === "sync" ? "Забираю Inbox" : "Забрать свежее из Inbox"}
        </button>
        <button type="button" disabled={busy !== ""} onClick={() => setConfirmRestore(true)} className="min-h-12 w-full rounded-2xl border border-over/50 text-red-300 disabled:opacity-60">
          Восстановить всю историю из Backups
        </button>
        <div className="space-y-2 pt-1">
          {(status?.recent_logs ?? []).map((log) => (
            <div key={log.id} className="rounded-2xl border border-white/10 px-3 py-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span>{syncTypeLabel(log.sync_type)}</span>
                <span className={log.status === "success" ? "text-deficit" : "text-over"}>{log.status === "success" ? "успех" : "ошибка"}</span>
              </div>
              <div className="text-xs text-slate-500">{formatStamp(log.created_at)} · {log.items_processed}</div>
              {log.details && <p className="mt-1 text-xs text-slate-400">{log.details}</p>}
            </div>
          ))}
          {status && status.recent_logs.length === 0 && <p className="text-sm text-slate-500">Операций синхронизации пока нет.</p>}
        </div>
      </article>

      {confirmRestore && (
        <div className="fixed inset-0 z-30 grid place-items-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-3xl border border-white/10 bg-ink p-4">
            <h3 className="text-lg font-semibold">Заменить локальную базу?</h3>
            <p className="mt-2 text-sm text-slate-300">Текущие записи будут удалены и собраны заново из зеркал Nutrition_Backups и остатков Inbox.</p>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <button type="button" onClick={() => setConfirmRestore(false)} className="min-h-12 rounded-2xl border border-white/10">Отмена</button>
              <button type="button" onClick={() => void runRestore()} className="min-h-12 rounded-2xl bg-over font-semibold">Восстановить</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function toForm(settings: Settings): Form {
  return {
    current_weight_kg: String(settings.current_weight_kg),
    daily_calorie_target: String(settings.daily_calorie_target),
    maintenance_calories: String(settings.maintenance_calories),
    daily_water_target_ml: String(settings.daily_water_target_ml),
  };
}

function Field({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-400">{label}</span>
      <input
        value={value}
        inputMode="decimal"
        onChange={(event) => onChange(event.target.value)}
        className="min-h-12 w-full rounded-2xl border border-white/10 bg-white/5 px-3 outline-none focus:border-deficit"
      />
    </label>
  );
}
