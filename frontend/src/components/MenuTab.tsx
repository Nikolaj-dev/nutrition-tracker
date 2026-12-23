import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf, peekCache } from "../api";
import { entryFromFood, toDish } from "../foods";
import { dayMonth, ru } from "../format";
import type { Dish, DishDraft, JournalFood } from "../types";
import { Icon } from "./Icons";
import { NutritionForm, type Nutrition } from "./NutritionForm";
import { ProductSheet } from "./ProductSheet";
import { ProductThumb } from "./ProductThumb";
import { Sheet } from "./Sheet";

type SheetState = { kind: "new" } | { kind: "edit"; dish: Dish } | { kind: "product"; food: JournalFood } | null;
type View = "dishes" | "products";

const SECTION_TITLES: Record<string, string> = {
  user: "Мои блюда",
  breakfasts: "Завтраки",
  lunches: "Обеды",
  dinners: "Ужины",
  snacks: "Перекусы",
  airfryer_dishes: "Аэрогриль",
  weekly: "Неделя",
  sauces: "Соусы",
};

/** MenuTab — вкладка меню: блюда для быстрого добавления и отдельный экран продуктов. */
export function MenuTab({ date, toast, deferDelete, active }: Shared & { active: boolean }) {
  const [view, setView] = useState<View>("dishes");
  const [dishes, setDishes] = useState<Dish[] | null>(null);
  const [foods, setFoods] = useState<JournalFood[] | null>(null);
  const [hiddenId, setHiddenId] = useState<number | null>(null);
  const [sheet, setSheet] = useState<SheetState>(null);
  const [error, setError] = useState("");

  /** load — параллельно грузит блюда меню и продукты из журнала. */
  async function load() {
    try {
      const [saved, journal] = await Promise.all([api.menu(), api.journalFoods()]);
      setDishes(saved.dishes);
      setFoods(journal.items);
    } catch (reason) {
      setError(messageOf(reason, view === "products" ? "Не удалось загрузить продукты" : "Не удалось загрузить меню"));
    }
  }

  useEffect(() => {
    if (!active) return;
    const savedDishes = peekCache<{ dishes: Dish[] }>("/api/menu");
    const savedFoods = peekCache<{ items: JournalFood[] }>("/api/products/from-journal");
    if (savedDishes) setDishes(savedDishes.dishes);
    if (savedFoods) setFoods(savedFoods.items);
    void load();
  }, [active]);

  /** create — сохраняет новое блюдо, в том числе из карточки продукта, и обновляет список. */
  async function create(value: Nutrition) {
    await api.createDish(toDish(value));
    setSheet(null);
    toast("Блюдо сохранено");
    await load();
  }

  /** update — сохраняет правку существующего блюда. */
  async function update(dish: Dish, value: Nutrition) {
    await api.updateDish(dish.id, toDish(value));
    setSheet(null);
    toast("Блюдо обновлено");
    await load();
  }

  /** apply — кладёт блюдо меню в журнал выбранного дня. */
  async function apply(dish: Dish) {
    try {
      await api.applyDish(dish.id, date);
      toast(`«${dish.name}» добавлено в журнал`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  /** addFood — добавляет продукт как новую запись выбранного дня. Без калорий в файле сначала открывает карточку. */
  async function addFood(food: JournalFood) {
    if (food.calories_known === false) {
      setSheet({ kind: "product", food });
      return;
    }
    try {
      await api.createEntry(entryFromFood(food, date));
      toast(`«${food.name}» добавлено в журнал`);
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

  /** remove — прячет блюдо и даёт 5 с на отмену; затем удаляет на сервере. */
  function remove(dish: Dish) {
    setSheet(null);
    setHiddenId(dish.id);
    deferDelete(
      `Блюдо «${dish.name}» удалено`,
      async () => {
        await api.deleteDish(dish.id);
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
              note={food.last_date ? `${food.uses > 1 ? `×${food.uses} · ` : ""}последний раз ${dayMonth(food.last_date)}` : food.calories_known === false ? "порция из плана, калории уточните" : "из плана"}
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

      {dishes !== null && shown.length === 0 && (
        <div className="item-card">
          <div className="item-meta">В меню пока пусто — добавьте блюдо или сохраните его из карточки продукта.</div>
        </div>
      )}
      {Object.entries(SECTION_TITLES).map(([section, title]) => {
        const group = shown.filter((dish) => (dish.section ?? "user") === section);
        if (group.length === 0) return null;
        return (
          <div key={section}>
            <div className="group-title">{title}</div>
            <div className="card-list">
              {group.map((dish) => (
                <FoodCard
                  key={dish.id}
                  food={dish}
                  onOpen={() => setSheet({ kind: "edit", dish })}
                  onAdd={() => void apply(dish)}
                />
              ))}
            </div>
          </div>
        );
      })}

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

type FoodCardProps = { food: DishDraft & { calories_known?: boolean }; note?: string; onOpen: () => void; onAdd: () => void };

/** FoodCard — строка блюда или продукта: тап открывает карточку, плюс сразу добавляет в журнал. */
function FoodCard({ food, note, onOpen, onAdd }: FoodCardProps) {
  return (
    <div className="dish-card">
      <button type="button" className="dish-body" onClick={onOpen}>
        <ProductThumb name={food.name} type={food.entry_type} size={44} />
        <div className="item-main">
          <div className="item-name">{food.name}</div>
          <div className="item-meta">
            {food.amount_text ? `${food.amount_text} • ` : ""}
            {"calories_known" in food && food.calories_known === false
              ? "калории не указаны"
              : food.protein || food.fat || food.carbs || food.fiber
                ? `${ru(food.calories)} HP • Б ${ru(food.protein, 1)} · Ж ${ru(food.fat, 1)} · У ${ru(food.carbs, 1)} · Кл ${ru(food.fiber, 1)}`
                : `${ru(food.calories)} HP`}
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
