import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { iconFor, ru } from "../format";
import type { Preset, PresetDraft } from "../types";
import { Icon } from "./Icons";
import { NutritionForm, type Nutrition } from "./NutritionForm";
import { Sheet } from "./Sheet";

type SheetState = { kind: "new" } | { kind: "edit"; preset: Preset } | null;

function toPresetDraft(value: Nutrition): PresetDraft {
  return {
    name: value.name,
    entry_type: value.entry_type,
    amount_text: value.amount_text,
    grams_est: value.grams_est,
    calories: value.calories,
    calories_dev: value.calories_dev,
    protein: value.protein,
    fat: value.fat,
    carbs: value.carbs,
    fiber: value.fiber,
  };
}

export function PresetsTab({ date, toast, deferDelete }: Shared) {
  const [presets, setPresets] = useState<Preset[] | null>(null);
  const [hiddenId, setHiddenId] = useState<number | null>(null);
  const [sheet, setSheet] = useState<SheetState>(null);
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

  async function create(value: Nutrition) {
    await api.createPreset(toPresetDraft(value));
    setSheet(null);
    toast("Пресет сохранён");
    await load();
  }

  async function update(preset: Preset, value: Nutrition) {
    await api.updatePreset(preset.id, toPresetDraft(value));
    setSheet(null);
    toast("Пресет обновлён");
    await load();
  }

  async function apply(preset: Preset) {
    try {
      await api.applyPreset(preset.id, date);
      toast(`«${preset.name}» добавлено в журнал`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  function remove(preset: Preset) {
    setSheet(null);
    setHiddenId(preset.id);
    deferDelete(
      `Пресет «${preset.name}» удалён`,
      async () => {
        await api.deletePreset(preset.id);
        await load();
        setHiddenId(null);
      },
      () => setHiddenId(null),
    );
  }

  const shown = (presets ?? []).filter((preset) => preset.id !== hiddenId);

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Быстрые пресеты</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <button type="button" className="btn-primary wide" onClick={() => setSheet({ kind: "new" })}>
        <Icon name="plus" size={16} /> Новый пресет
      </button>
      <div className="card-list">
        {presets !== null && shown.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Пресетов пока нет — сохраните частое блюдо, чтобы добавлять его одним нажатием.</div>
          </div>
        )}
        {shown.map((preset) => (
          <div key={preset.id} className="preset-card">
            <button type="button" className="preset-body" onClick={() => setSheet({ kind: "edit", preset })}>
              <div className="item-name">{iconFor(preset.name, preset.entry_type)} {preset.name}</div>
              <div className="item-meta">
                {ru(preset.calories)} HP • Б {ru(preset.protein, 1)} · Ж {ru(preset.fat, 1)} · У {ru(preset.carbs, 1)} · Кл {ru(preset.fiber, 1)}
                {preset.entry_type === "drink" && preset.grams_est > 0 ? ` • 💧 ${ru(preset.grams_est)} мл` : ""}
              </div>
            </button>
            <button type="button" className="plus-btn" aria-label={`Добавить «${preset.name}» в журнал`} onClick={() => void apply(preset)}>
              <Icon name="plus" size={18} />
            </button>
          </div>
        ))}
      </div>

      {sheet?.kind === "new" && (
        <Sheet title="Новый пресет" onClose={() => setSheet(null)}>
          <NutritionForm initial={{}} withTime={false} submitLabel="Сохранить пресет" onSubmit={create} />
        </Sheet>
      )}
      {sheet?.kind === "edit" && (
        <Sheet title="Редактировать пресет" onClose={() => setSheet(null)}>
          <NutritionForm
            initial={sheet.preset}
            withTime={false}
            submitLabel="Сохранить"
            onSubmit={(value) => update(sheet.preset, value)}
            onDelete={() => remove(sheet.preset)}
            deleteLabel="Удалить пресет"
          />
        </Sheet>
      )}
    </section>
  );
}
