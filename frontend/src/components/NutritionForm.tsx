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
} & Record<NumberField, number>;

type Draft = Omit<Nutrition, NumberField> & Record<NumberField, string>;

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
  };
  for (const key of NUMBER_FIELDS) {
    const value = source[key];
    draft[key] = value ? String(value) : "";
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

export function NutritionForm({ initial, withTime, submitLabel, onSubmit, onDelete, deleteLabel = "Удалить" }: Props) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(initial));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const drink = draft.entry_type === "drink";

  const bind = (key: keyof Draft) => ({
    value: draft[key],
    onChange: (event: { target: { value: string } }) => setDraft({ ...draft, [key]: event.target.value }),
  });

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const name = draft.name.trim();
      if (!name) throw new Error("Введите название");
      if (withTime && !/^\d{2}:\d{2}$/.test(draft.time)) throw new Error("Укажите время");
      const numbers = Object.fromEntries(NUMBER_FIELDS.map((key) => [key, parseNumber(draft[key])])) as Record<NumberField, number>;
      setBusy(true);
      await onSubmit({ ...draft, name, amount_text: draft.amount_text.trim(), ...numbers });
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
          <input className="form-input" inputMode="decimal" {...bind("grams_est")} />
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
      {drink && <div className="item-meta">Объём напитка засчитывается в гидратацию.</div>}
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
