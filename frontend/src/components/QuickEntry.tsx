import { useEffect, useRef, useState } from "react";
import { Mic, Trash2 } from "lucide-react";
import { useData } from "../dev/DevMode";
import type { EntryType, QuickEntry as QuickEntryItem } from "../types";

const RECORD_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
const MAX_RECORD_MS = 45_000;

type PreviewRow = {
  id: string;
  recorded_at: string;
  entry_type: EntryType;
  item_name: string;
  amount_text: string;
  grams_est: string;
  calories: string;
  protein: string;
  fat: string;
  carbs: string;
};

function recordingMime(): string {
  if (typeof MediaRecorder === "undefined") return "";
  return RECORD_TYPES.find((item) => MediaRecorder.isTypeSupported(item)) ?? "";
}

function asNumber(value: string): number {
  if (!value.trim()) return 0;
  const parsed = Number(value.replace(",", "."));
  if (!Number.isFinite(parsed) || parsed < 0) throw new Error("Числа должны быть нулём или больше");
  return parsed;
}

function toRow(entry: QuickEntryItem): PreviewRow {
  return {
    id: entry.id,
    recorded_at: entry.recorded_at,
    entry_type: entry.entry_type,
    item_name: entry.item_name,
    amount_text: entry.amount_text,
    grams_est: String(entry.grams_est),
    calories: String(entry.calories),
    protein: String(entry.protein),
    fat: String(entry.fat),
    carbs: String(entry.carbs),
  };
}

export function QuickEntry({ onSaved }: { onSaved: () => Promise<void> | void }) {
  const api = useData();
  const apiRef = useRef(api);
  apiRef.current = api;
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);
  const [text, setText] = useState("");
  const [rows, setRows] = useState<PreviewRow[]>([]);
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [parsing, setParsing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const voiceSupported = typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearTimeout(timerRef.current);
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  function releaseMic() {
    if (timerRef.current) window.clearTimeout(timerRef.current);
    timerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    recorderRef.current = null;
  }

  async function finishRecording(blob: Blob) {
    setListening(false);
    releaseMic();
    if (blob.size < 200) {
      setError("Запись слишком короткая. Нажмите микрофон, скажите фразу и нажмите ещё раз.");
      return;
    }
    setTranscribing(true);
    setError("");
    try {
      const result = await apiRef.current.transcribeSpeech(blob);
      const spoken = result.text.trim();
      if (!spoken) throw new Error("Речь не распознана. Скажите фразу ещё раз.");
      setText((current) => [current.trim(), spoken].filter(Boolean).join(" "));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось распознать речь");
    } finally {
      setTranscribing(false);
    }
  }

  async function toggleVoice() {
    if (recorderRef.current && recorderRef.current.state === "recording") {
      recorderRef.current.stop();
      return;
    }
    if (!voiceSupported) {
      setError("Этот браузер не умеет записывать микрофон.");
      return;
    }
    setError("");
    setNote("");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError("Разрешите доступ к микрофону в браузере и нажмите кнопку ещё раз.");
      return;
    }
    const mime = recordingMime();
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    const chunks: Blob[] = [];
    recorder.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: recorder.mimeType || mime || "audio/webm" });
      void finishRecording(blob);
    };
    streamRef.current = stream;
    recorderRef.current = recorder;
    recorder.start();
    setListening(true);
    timerRef.current = window.setTimeout(() => {
      if (recorder.state === "recording") recorder.stop();
    }, MAX_RECORD_MS);
  }

  async function onParse() {
    setParsing(true);
    setError("");
    setNote("");
    try {
      if (!text.trim()) throw new Error("Введите или надиктуйте, что вы съели");
      const result = await apiRef.current.parseFood(text.trim());
      if (!result.entries.length) throw new Error("Gemini не вернул ни одной позиции");
      setRows(result.entries.map(toRow));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось разобрать текст");
    } finally {
      setParsing(false);
    }
  }

  function update(index: number, patch: Partial<PreviewRow>) {
    setRows((current) => current.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row)));
  }

  async function onSave() {
    setSaving(true);
    setError("");
    setNote("");
    try {
      if (!rows.length) throw new Error("Нет позиций для сохранения");
      const entries: QuickEntryItem[] = rows.map((row) => {
        if (!row.item_name.trim()) throw new Error("У каждой позиции должно быть название");
        return {
          id: row.id,
          recorded_at: row.recorded_at,
          entry_type: row.entry_type,
          item_name: row.item_name.trim(),
          amount_text: row.amount_text.trim(),
          grams_est: asNumber(row.grams_est),
          calories: asNumber(row.calories),
          protein: asNumber(row.protein),
          fat: asNumber(row.fat),
          carbs: asNumber(row.carbs),
          photo: "",
        };
      });
      const result = await apiRef.current.saveBulk(entries);
      setRows([]);
      setText("");
      const driveNote = result.drive_status === "success" ? result.drive_details : result.drive_details || result.details;
      setNote(`${result.details} ${driveNote}`.trim());
      await onSaved();
      if (result.drive_status !== "success") setError(result.drive_details);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="space-y-3 rounded-3xl border border-white/10 bg-slate-900/80 p-4">
      <h2 className="text-base font-semibold">Добавить приём пищи</h2>
      <textarea
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="Например: кофе с молоком и двумя кубиками сахара"
        className="min-h-24 w-full rounded-2xl border border-white/10 bg-white/5 px-3 py-2 text-sm outline-none focus:border-deficit"
      />
      <div className="flex gap-2">
        <button
          type="button"
          aria-label="Голосовой ввод"
          aria-pressed={listening}
          disabled={!voiceSupported || transcribing}
          title="Нажмите, скажите фразу и нажмите ещё раз"
          onClick={() => void toggleVoice()}
          className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl border ${listening ? "border-over bg-over/20 text-red-200" : "border-white/10 bg-white/5"} disabled:opacity-40`}
        >
          <Mic size={18} />
        </button>
        <button type="button" disabled={parsing || transcribing || listening} onClick={() => void onParse()} className="min-h-11 flex-1 rounded-2xl bg-deficit font-semibold text-ink disabled:opacity-60">
          {parsing ? "Разбираю" : "Разобрать"}
        </button>
      </div>
      <p className="text-xs text-slate-400">
        {listening ? "Слушаю… нажмите микрофон ещё раз, когда закончите." : transcribing ? "Распознаю речь." : "Нажмите микрофон, скажите фразу и нажмите ещё раз. Текст можно и просто вписать."}
      </p>
      {note && <p className="rounded-2xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-slate-300">{note}</p>}
      {error && <p className="rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm text-red-200">{error}</p>}
      {rows.length > 0 && (
        <div className="space-y-2">
          {rows.map((row, index) => (
            <article key={row.id} className="space-y-2 rounded-2xl border border-white/10 bg-black/20 p-3">
              <div className="flex items-start gap-2">
                <input
                  aria-label="Название"
                  value={row.item_name}
                  onChange={(event) => update(index, { item_name: event.target.value })}
                  className="min-h-11 min-w-0 flex-1 rounded-xl border border-white/10 bg-white/5 px-3 text-sm outline-none focus:border-deficit"
                />
                <button type="button" aria-label="Удалить позицию" onClick={() => setRows((current) => current.filter((_, rowIndex) => rowIndex !== index))} className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-slate-400">
                  <Trash2 size={16} />
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button type="button" onClick={() => update(index, { entry_type: row.entry_type === "food" ? "drink" : "food" })} className="min-h-10 rounded-xl border border-white/10 text-sm">
                  {row.entry_type === "drink" ? "Напиток" : "Еда"}
                </button>
                <input aria-label="Порция" value={row.amount_text} onChange={(event) => update(index, { amount_text: event.target.value })} className="min-h-10 rounded-xl border border-white/10 bg-white/5 px-3 text-sm outline-none focus:border-deficit" />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <NumberField label="Вес" value={row.grams_est} onChange={(value) => update(index, { grams_est: value })} />
                <NumberField label="Ккал" value={row.calories} onChange={(value) => update(index, { calories: value })} />
                <NumberField label="Белки" value={row.protein} onChange={(value) => update(index, { protein: value })} />
                <NumberField label="Жиры" value={row.fat} onChange={(value) => update(index, { fat: value })} />
                <NumberField label="Углеводы" value={row.carbs} onChange={(value) => update(index, { carbs: value })} />
              </div>
            </article>
          ))}
          <button type="button" disabled={saving} onClick={() => void onSave()} className="min-h-12 w-full rounded-2xl bg-deficit font-semibold text-ink disabled:opacity-60">
            {saving ? "Сохраняю" : "Сохранить и синхронизировать"}
          </button>
        </div>
      )}
    </section>
  );
}

function NumberField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="block text-xs text-slate-400">
      {label}
      <input value={value} inputMode="decimal" onChange={(event) => onChange(event.target.value)} className="mt-1 min-h-10 w-full rounded-xl border border-white/10 bg-white/5 px-2 text-sm text-white outline-none focus:border-deficit" />
    </label>
  );
}
