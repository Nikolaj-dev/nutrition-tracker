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

type SheetState = { kind: "new" } | { kind: "edit"; dish: Preset } | { kind: "product"; food: JournalFood } | null;
type View = "dishes" | "products";

/** MenuTab — вкладка меню: блюда для быстрого добавления и отдельный экран продуктов. */
export function MenuTab({ date, toast, deferDelete, active }: Shared & { active: boolean }) {
  const [view, setView] = useState<View>("dishes");
  const [dishes, setDishes] = useState<Preset[] | null>(null);
  const [foods, setFoods] = useState<JournalFood[] | null>(null);
  const [hiddenId, setHiddenId] = useState<number | null>(null);
  const [sheet, setSheet] = useState<SheetState>(null);
  const [error, setError] = useState("");

  /** load — параллельно грузит блюда меню и продукты из журнала. */
  async function load() {
    try {
      const [saved, journal] = await Promise.all([api.presets(), api.journalFoods()]);
      setDishes(saved.presets);
      setFoods(journal.items);
    } catch (reason) {
      setError(messageOf(reason, view === "products" ? "Не удалось загрузить продукты" : "Не удалось загрузить меню"));
    }
  }

  useEffect(() => {
    if (!active) return;
    const savedDishes = peekCache<{ presets: Preset[] }>("/api/presets");
    const savedFoods = peekCache<{ items: JournalFood[] }>("/api/presets/from-journal");
    if (savedDishes) setDishes(savedDishes.presets);
    if (savedFoods) setFoods(savedFoods.items);
    void load();
  }, [active]);

  /** create — сохраняет новое блюдо, в том числе из карточки продукта, и обновляет список. */
  async function create(value: Nutrition) {
    await api.createPreset(toPreset(value));
    setSheet(null);
    toast("Блюдо сохранено");
    await load();
  }

  /** update — сохраняет правку существующего блюда. */
  async function update(dish: Preset, value: Nutrition) {
    await api.updatePreset(dish.id, toPreset(value));
    setSheet(null);
    toast("Блюдо обновлено");
    await load();
  }

  /** apply — кладёт блюдо меню в журнал выбранного дня. */
  async function apply(dish: Preset) {
    try {
      await api.applyPreset(dish.id, date);
      toast(`«${dish.name}» добавлено в журнал`);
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

  /** remove — прячет блюдо и даёт 5 с на отмену; затем удаляет на сервере. */
  function remove(dish: Preset) {
    setSheet(null);
    setHiddenId(dish.id);
    deferDelete(
      `Блюдо «${dish.name}» удалено`,
      async () => {
        await api.deletePreset(dish.id);
        await load();
        setHiddenId(null);
      },
      () => setHiddenId(null),
    );
  }

  /** shown — блюда без карточки, которую сейчас удаляют с отменой. */
  const shown = (dishes ?? []).filter((dish) => dish.id !== hiddenId);

  if (view === "products") {
    return (
      <section>
        <div className="section-head">
          <button type="button" className="btn-outline" onClick={() => setView("dishes")}>
            ← Меню
          </button>
          <h2 className="section-title">Продукты</h2>
        </div>
        {error && <div className="detail-box error">{error}</div>}
        <div className="item-meta subtle products-lead">Одна карточка на продукт · тап — фото, название и дубли</div>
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
              onOpen={() => setSheet({ kind: "product", food })}
              onAdd={() => void addFood(food)}
            />
          ))}
        </div>
        {sheet?.kind === "product" && (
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

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Меню</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <div className="quick-actions">
        <button type="button" className="btn-primary" onClick={() => setSheet({ kind: "new" })}>
          <Icon name="plus" size={16} /> Новое блюдо
        </button>
        <button type="button" className="btn-outline" onClick={() => setView("products")}>
          Продукты
        </button>
      </div>

      <div className="group-title">Блюда</div>
      <div className="card-list">
        {dishes !== null && shown.length === 0 && (
          <div className="item-card">
            <div className="item-meta">В меню пока пусто — добавьте блюдо или сохраните его из карточки продукта.</div>
          </div>
        )}
        {shown.map((dish) => (
          <FoodCard
            key={dish.id}
            food={dish}
            onOpen={() => setSheet({ kind: "edit", dish })}
            onAdd={() => void apply(dish)}
          />
        ))}
      </div>

      {sheet?.kind === "new" && (
        <Sheet title="Новое блюдо" onClose={() => setSheet(null)}>
          <NutritionForm initial={{}} withTime={false} submitLabel="Сохранить в меню" onSubmit={create} />
        </Sheet>
      )}
      {sheet?.kind === "edit" && (
        <Sheet title="Редактировать блюдо" onClose={() => setSheet(null)}>
          <NutritionForm
            initial={sheet.dish}
            withTime={false}
            submitLabel="Сохранить"
            onSubmit={(value) => update(sheet.dish, value)}
            onDelete={() => remove(sheet.dish)}
            deleteLabel="Удалить блюдо"
          />
        </Sheet>
      )}
    </section>
  );
}

type FoodCardProps = { food: PresetDraft; note?: string; onOpen: () => void; onAdd: () => void };

/** FoodCard — строка блюда или продукта: тап открывает карточку, плюс сразу добавляет в журнал. */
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
