import { useState, type FormEvent } from "react";
import { messageOf } from "../api";
import { parseNumber } from "../format";
import type { EntryType } from "../types";

const NUMBER_FIELDS = ["grams_est", "calories", "calories_dev", "protein", "fat", "carbs", "fiber"] as const;
type NumberField = (typeof NUMBER_FIELDS)[number];

export type Nutrition = {
  name: string;
  entry_type: EntryType;
  time: string;
  amount_text: string;
  /** null lets the server estimate it from the volume and the dry matter. */
  water_ml: number | null;
} & Record<NumberField, number>;

type Draft = Omit<Nutrition, NumberField | "water_ml"> & Record<NumberField | "water_ml", string>;

/** toDraft — черновик формы из частичных данных записи или блюда. Числа кладёт строками, чтобы поля можно было очистить. */
export function toDraft(source: Partial<Nutrition>): Draft {
  const draft: Draft = {
    name: source.name ?? "",
    entry_type: source.entry_type ?? "food",
    time: source.time ?? "",
    amount_text: source.amount_text ?? "",
    grams_est: "",
    calories: "",
    calories_dev: "",
    protein: "",
    fat: "",
    carbs: "",
    fiber: "",
    water_ml: source.water_ml || source.water_ml === 0 ? String(source.water_ml) : "",
  };
  for (const field of NUMBER_FIELDS) {
    const value = source[field];
    draft[field] = value ? String(value) : "";
  }
  return draft;
}

type Props = {
  initial: Partial<Nutrition>;
  withTime: boolean;
  submitLabel: string;
  onSubmit: (value: Nutrition) => Promise<void>;
  onDelete?: () => void;
  deleteLabel?: string;
};

/** NutritionForm — общая форма записи журнала и блюда меню: название, порция, КБЖУ и вода. Числа разбирает parseNumber при отправке. */
export function NutritionForm({ initial, withTime, submitLabel, onSubmit, onDelete, deleteLabel = "Удалить" }: Props) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(initial));
  const [waterTouched, setWaterTouched] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const drink = draft.entry_type === "drink";

  /** bind — value/onChange для текстового поля черновика, чтобы не повторять обработчик у каждого input. */
  const bind = (key: keyof Draft) => ({
    value: draft[key],
    onChange: (event: { target: { value: string } }) => setDraft({ ...draft, [key]: event.target.value }),
  });

  /** changeVolume — меняет вес/объём и, если воду ещё не трогали вручную, масштабирует сохранённую долю воды. */
  function changeVolume(value: string) {
    const next = { ...draft, grams_est: value };
    const previousGrams = initial.grams_est ?? 0;
    // Keeps the saved water share when only the portion changes.
    if (!waterTouched && initial.water_ml != null && previousGrams > 0) {
      next.water_ml = String(Math.round(((initial.water_ml * parseNumber(value)) / previousGrams) * 10) / 10);
    }
    setDraft(next);
  }

  /** submit — проверяет название и время, собирает числа и отдаёт Nutrition родителю. */
  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const name = draft.name.trim();
      if (!name) throw new Error("Введите название");
      if (withTime && !/^\d{2}:\d{2}$/.test(draft.time)) throw new Error("Укажите время");
      const numbers = Object.fromEntries(NUMBER_FIELDS.map((field) => [field, parseNumber(draft[field])])) as Record<NumberField, number>;
      const water_ml = draft.water_ml.trim() ? parseNumber(draft.water_ml) : null;
      setBusy(true);
      await onSubmit({ ...draft, name, amount_text: draft.amount_text.trim(), ...numbers, water_ml });
    } catch (reason) {
      setError(messageOf(reason, "Не удалось сохранить"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="nform" onSubmit={(event) => void submit(event)}>
      <label className="nfield wide">
        <span className="nlabel">Название</span>
        <input className="form-input" placeholder="Например, гречка с курицей" {...bind("name")} />
      </label>
      <div className="seg-row compact">
        {(["food", "drink"] as const).map((type) => (
          <button
            key={type}
            type="button"
            className={`seg-btn${draft.entry_type === type ? " active" : ""}`}
            onClick={() => setDraft({ ...draft, entry_type: type })}
          >
            {type === "food" ? "Еда" : "Напиток"}
          </button>
        ))}
      </div>
      <div className="ngrid">
        {withTime && (
          <label className="nfield">
            <span className="nlabel">Время</span>
            <input type="time" className="form-input" {...bind("time")} />
          </label>
        )}
        <label className="nfield">
          <span className="nlabel">Порция</span>
          <input className="form-input" placeholder={drink ? "1 кружка" : "1 тарелка"} {...bind("amount_text")} />
        </label>
        <label className="nfield">
          <span className="nlabel">{drink ? "Объём, мл" : "Вес, г"}</span>
          <input className="form-input" inputMode="decimal" value={draft.grams_est} onChange={(event) => changeVolume(event.target.value)} />
        </label>
        <label className="nfield">
          <span className="nlabel">Вода, мл</span>
          <input
            className="form-input"
            inputMode="decimal"
            placeholder={drink ? "авто" : "0"}
            value={draft.water_ml}
            onChange={(event) => {
              setWaterTouched(true);
              setDraft({ ...draft, water_ml: event.target.value });
            }}
          />
        </label>
        <label className="nfield">
          <span className="nlabel">HP (ккал)</span>
          <input className="form-input" inputMode="decimal" {...bind("calories")} />
        </label>
        <label className="nfield">
          <span className="nlabel">Погрешность, ±HP</span>
          <input className="form-input" inputMode="decimal" {...bind("calories_dev")} />
        </label>
        <label className="nfield">
          <span className="nlabel">Белки, г</span>
          <input className="form-input" inputMode="decimal" {...bind("protein")} />
        </label>
        <label className="nfield">
          <span className="nlabel">Жиры, г</span>
          <input className="form-input" inputMode="decimal" {...bind("fat")} />
        </label>
        <label className="nfield">
          <span className="nlabel">Углеводы, г</span>
          <input className="form-input" inputMode="decimal" {...bind("carbs")} />
        </label>
        <label className="nfield">
          <span className="nlabel">Клетчатка, г</span>
          <input className="form-input" inputMode="decimal" {...bind("fiber")} />
        </label>
      </div>
      <div className="item-meta">
        В гидратацию идёт только вода из порции: в 500 мл кофе с молоком её ~475 мл, в супе ~90%. Пусто у напитка — посчитаю как объём минус БЖУ.
      </div>
      {error && <div className="detail-box error">{error}</div>}
      <button type="submit" className="btn-primary wide" disabled={busy}>
        {busy ? "Сохраняю…" : submitLabel}
      </button>
      {onDelete && (
        <button type="button" className="btn-sm wide danger" disabled={busy} onClick={onDelete}>
          {deleteLabel}
        </button>
      )}
    </form>
  );
}
