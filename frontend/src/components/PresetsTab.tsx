import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { iconFor, parseNumber, ru } from "../format";
import type { Preset } from "../types";

const EMPTY = { name: "", hp: "", protein: "", fat: "", carbs: "", ml: "" };

export function PresetsTab({ date, toast }: Shared) {
  const [presets, setPresets] = useState<Preset[] | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");

  async function load() {
    try {
      setPresets((await api.presets()).presets);
    } catch (reason) {
      setError(messageOf(reason, "Не удалось загрузить пресеты"));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function add() {
    const name = form.name.trim();
    if (!name) return toast("Введите название");
    try {
      const ml = parseNumber(form.ml);
      await api.createPreset({
        name,
        entry_type: ml > 0 ? "drink" : "food",
        amount_text: ml > 0 ? `~${ml} мл` : "",
        grams_est: ml,
        calories: parseNumber(form.hp),
        calories_dev: 0,
        protein: parseNumber(form.protein),
        fat: parseNumber(form.fat),
        carbs: parseNumber(form.carbs),
        fiber: 0,
      });
      setForm(EMPTY);
      toast("Пресет сохранён");
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось сохранить пресет"));
    }
  }

  async function apply(preset: Preset) {
    try {
      await api.applyPreset(preset.id, date);
      toast(`Добавлено: ${preset.name}`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  async function remove(preset: Preset) {
    try {
      await api.deletePreset(preset.id);
      toast("Пресет удалён");
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось удалить пресет"));
    }
  }

  const field = (key: keyof typeof EMPTY) => ({
    value: form[key],
    onChange: (event: { target: { value: string } }) => setForm({ ...form, [key]: event.target.value }),
  });

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Быстрые пресеты</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <div className="form-row">
        <input type="text" className="form-input" placeholder="Название (напр. Кофе + молоко + 2 сахара)" {...field("name")} />
        <input type="number" className="form-input narrow" placeholder="HP" {...field("hp")} />
        <button type="button" className="btn-sm" onClick={() => void add()}>Сохранить</button>
      </div>
      <div className="form-row">
        <input type="number" className="form-input" placeholder="Б, г" {...field("protein")} />
        <input type="number" className="form-input" placeholder="Ж, г" {...field("fat")} />
        <input type="number" className="form-input" placeholder="У, г" {...field("carbs")} />
        <input type="number" className="form-input" placeholder="мл (напиток)" {...field("ml")} />
      </div>
      <div className="card-list">
        {presets?.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Пресетов пока нет — сохраните частое блюдо, чтобы добавлять его одним нажатием.</div>
          </div>
        )}
        {(presets ?? []).map((preset) => (
          <div key={preset.id} className="preset-card">
            <div>
              <div className="item-name">{iconFor(preset.name, preset.entry_type)} {preset.name}</div>
              <div className="item-meta">
                +{ru(preset.calories)} HP • Б:{ru(preset.protein, 1)} Ж:{ru(preset.fat, 1)} У:{ru(preset.carbs, 1)} Кл:{ru(preset.fiber, 1)}
                {preset.entry_type === "drink" && preset.grams_est > 0 ? ` • Вода +${ru(preset.grams_est)} мл` : ""}
              </div>
            </div>
            <div className="preset-actions">
              <button type="button" className="btn-sm danger" aria-label="Удалить пресет" onClick={() => void remove(preset)}>✕</button>
              <button type="button" className="plus-btn" aria-label="Добавить в журнал" onClick={() => void apply(preset)}>+</button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
