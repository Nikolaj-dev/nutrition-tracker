import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf, peekCache } from "../api";
import { entryFromFood, toPreset } from "../foods";
import { dayMonth, ru } from "../format";
import type { JournalFood, Preset, PresetDraft } from "../types";
import { Icon } from "./Icons";
import { NutritionForm, type Nutrition } from "./NutritionForm";
import { ProductSheet } from "./ProductSheet";
import { ProductThumb } from "./ProductThumb";
import { Sheet } from "./Sheet";

type SheetState = { kind: "new" } | { kind: "edit"; preset: Preset } | { kind: "pin"; food: JournalFood } | null;

/** PresetsTab — вкладка быстрых пресетов и продуктов из журнала. Можно добавить в сегодняшний день, создать, править и удалить. */
export function PresetsTab({ date, toast, deferDelete, active }: Shared & { active: boolean }) {
  const [presets, setPresets] = useState<Preset[] | null>(null);
  const [foods, setFoods] = useState<JournalFood[] | null>(null);
  const [hiddenId, setHiddenId] = useState<number | null>(null);
  const [sheet, setSheet] = useState<SheetState>(null);
  const [error, setError] = useState("");

  /** load — параллельно грузит сохранённые пресеты и продукты журнала. */
  async function load() {
    try {
      const [saved, journal] = await Promise.all([api.presets(), api.journalFoods()]);
      setPresets(saved.presets);
      setFoods(journal.items);
    } catch (reason) {
      setError(messageOf(reason, "Не удалось загрузить пресеты"));
    }
  }

  useEffect(() => {
    if (!active) return;
    const savedPresets = peekCache<{ presets: Preset[] }>("/api/presets");
    const savedFoods = peekCache<{ items: JournalFood[] }>("/api/presets/from-journal");
    if (savedPresets) setPresets(savedPresets.presets);
    if (savedFoods) setFoods(savedFoods.items);
    void load();
  }, [active]);

  /** create — сохраняет новый пресет (в том числе закреплённый из карточки продукта) и обновляет список. */
  async function create(value: Nutrition) {
    await api.createPreset(toPreset(value));
    setSheet(null);
    toast("Пресет сохранён");
    await load();
  }

  /** update — сохраняет правку существующего пресета. */
  async function update(preset: Preset, value: Nutrition) {
    await api.updatePreset(preset.id, toPreset(value));
    setSheet(null);
    toast("Пресет обновлён");
    await load();
  }

  /** apply — кладёт пресет в журнал выбранного дня. */
  async function apply(preset: Preset) {
    try {
      await api.applyPreset(preset.id, date);
      toast(`«${preset.name}» добавлено в журнал`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  /** addFood — добавляет продукт из журнала как новую запись выбранного дня. */
  async function addFood(food: JournalFood) {
    try {
      await api.createEntry(entryFromFood(food, date));
      toast(`«${food.name}» добавлено в журнал`);
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  /** remove — прячет пресет и даёт 5 с на отмену; затем удаляет на сервере. */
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

  /** shown — список пресетов без карточки, которую сейчас удаляют с отменой. */
  const shown = (presets ?? []).filter((preset) => preset.id !== hiddenId);

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Быстрые пресеты</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <button type="button" className="btn-primary wide" onClick={() => setSheet({ kind: "new" })}>
        <Icon name="plus" size={16} /> Новый пресет
      </button>

      <div className="group-title">Мои пресеты</div>
      <div className="card-list">
        {presets !== null && shown.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Сохранённых пресетов нет — закрепите продукт из журнала ниже или создайте новый.</div>
          </div>
        )}
        {shown.map((preset) => (
          <FoodCard
            key={preset.id}
            food={preset}
            onOpen={() => setSheet({ kind: "edit", preset })}
            onAdd={() => void apply(preset)}
          />
        ))}
      </div>

      <div className="group-title">
        Продукты из журнала <span>одна карточка на продукт · тап — фото и дубли</span>
      </div>
      <div className="card-list">
        {foods !== null && foods.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Здесь появятся продукты, которые вы добавляли в журнал.</div>
          </div>
        )}
        {(foods ?? []).map((food) => (
          <FoodCard
            key={food.key}
            food={food}
            note={`${food.uses > 1 ? `×${food.uses} · ` : ""}последний раз ${dayMonth(food.last_date)}`}
            onOpen={() => setSheet({ kind: "pin", food })}
            onAdd={() => void addFood(food)}
          />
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
      {sheet?.kind === "pin" && (
        <ProductSheet
          food={sheet.food}
          onClose={() => setSheet(null)}
          onPin={create}
          toast={toast}
          onChanged={(message) => {
            setSheet(null);
            toast(message);
            void load();
          }}
        />
      )}
    </section>
  );
}

type FoodCardProps = { food: PresetDraft; note?: string; onOpen: () => void; onAdd: () => void };

/** FoodCard — строка пресета или продукта журнала: тап открывает карточку, плюс сразу добавляет в журнал. */
function FoodCard({ food, note, onOpen, onAdd }: FoodCardProps) {
  return (
    <div className="preset-card">
      <button type="button" className="preset-body" onClick={onOpen}>
        <ProductThumb name={food.name} type={food.entry_type} size={44} />
        <div className="item-main">
          <div className="item-name">{food.name}</div>
          <div className="item-meta">
            {food.amount_text ? `${food.amount_text} • ` : ""}
            {ru(food.calories)} HP • Б {ru(food.protein, 1)} · Ж {ru(food.fat, 1)} · У {ru(food.carbs, 1)} · Кл {ru(food.fiber, 1)}
          </div>
          {note && <div className="item-meta subtle">{note}</div>}
        </div>
      </button>
      <button type="button" className="plus-btn" aria-label={`Добавить «${food.name}» в журнал`} onClick={onAdd}>
        <Icon name="plus" size={18} />
      </button>
    </div>
  );
}
