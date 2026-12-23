import { useEffect, useRef, useState } from "react";
import type { Shared } from "../App";
import { api, isDevMode, messageOf, peekCache } from "../api";
import { OVER_COLOR, dayMonth, formatTime, hpColor, nowTimeInZone, ru, shiftDate, todayKey, zonedIso } from "../format";
import { ACHIEVEMENT_COUNT, achievement, balanceColor, daysLabel, heroLevel, heroRank, unlockedCount } from "../game";
import { SYNCED_EVENT } from "../offline";
import type { Dashboard, Entry, EntryDraft, Preset } from "../types";
import { Icon } from "./Icons";
import { NutritionForm, type Nutrition } from "./NutritionForm";
import { ProductThumb } from "./ProductThumb";
import { Sheet } from "./Sheet";

const R = 70;
const SEEN_KEY = "anemobook-achievement-seen";
const CIRC = 2 * Math.PI * R;
const WATER_STEP = 300;
const DAY_CLOSES_AT_HOUR = 21;
const CRITICAL_SHORTFALL = 0.7;

/** ringFill — градиент заполненной дуги HP. Одна заливка вместо десятков сегментов, цвет тот же: от красного к зелёному коридору. */
function ringFill(ratio: number, corridorStart: number): string {
  const end = Math.max(0, Math.min(1, ratio));
  if (end <= 0) return "transparent";
  const stops = Array.from({ length: 9 }, (_, index) => {
    const at = (end * index) / 8;
    return `${hpColor(at, corridorStart)} ${at * 360}deg`;
  });
  stops.push(`transparent ${end * 360}deg`);
  return `conic-gradient(from -90deg, ${stops.join(", ")})`;
}

type SheetState = { kind: "menu" } | { kind: "manual" } | { kind: "edit"; entry: Entry } | null;
type Props = Shared & { active: boolean; addIntent: boolean; clearAddIntent: () => void };
type Badge = "ok" | "alert" | null;

/** toEntryDraft — черновик API из формы питания на выбранный день. Собирает ISO-время и копирует КБЖУ. */
function toEntryDraft(value: Nutrition, day: string): EntryDraft {
  return {
    recorded_at: zonedIso(day, value.time),
    consumed_date: day,
    entry_type: value.entry_type,
    item_name: value.name,
    amount_text: value.amount_text,
    grams_est: value.grams_est,
    calories: value.calories,
    calories_dev: value.calories_dev,
    protein: value.protein,
    fat: value.fat,
    carbs: value.carbs,
    fiber: value.fiber,
    water_ml: value.water_ml,
  };
}

/** withoutEntry — день без записи, которую сейчас удаляют: вычитает HP, БЖУ и воду, чтобы экран сразу обновился. */
function withoutEntry(data: Dashboard, entry: Entry | undefined): Dashboard {
  if (!entry) return data;
  const liquid = entry.water_ml ?? 0;
  return {
    ...data,
    drinks_ml: data.drinks_ml - liquid,
    entries: data.entries.filter((item) => item.id !== entry.id),
    eaten_calories: data.eaten_calories - entry.calories,
    calories_dev: data.calories_dev - entry.calories_dev,
    protein: data.protein - entry.protein,
    fat: data.fat - entry.fat,
    carbs: data.carbs - entry.carbs,
    fiber: data.fiber - entry.fiber,
    liquid_ml: data.liquid_ml - liquid,
  };
}

/** JournalTab — главный экран дня: кольцо HP, вода, БЖУ, список провизии и шторки добавления. */
export function JournalTab({ date, setDate, goTo, openSettings, toast, deferDelete, active, addIntent, clearAddIntent }: Props) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState(false);
  const [sheet, setSheet] = useState<SheetState>(null);
  const [hiddenId, setHiddenId] = useState<string | null>(null);
  const previous = useRef<{ date: string; hp: number } | null>(null);
  const requestId = useRef(0);

  /** show — кладёт день на экран; если HP выросло в тот же день, запускает вспышку «лечения». */
  function show(next: Dashboard) {
    const before = previous.current;
    if (before && before.date === next.date && next.eaten_calories > before.hp) {
      setFlash(false);
      requestAnimationFrame(() => setFlash(true));
    }
    previous.current = { date: next.date, hp: next.eaten_calories };
    setData(next);
    announce(unlockedCount(next.best_streak));
  }

  /** announce — тост о новой ачивке и запись увиденного рекорда в localStorage. В DEV молчит. */
  function announce(unlocked: number) {
    if (isDevMode()) return;
    const seen = localStorage.getItem(SEEN_KEY);
    if (seen !== null && unlocked > Number(seen)) toast(`🏆 Новая ачивка: ${achievement(unlocked).title}`);
    if (seen === null || unlocked > Number(seen)) localStorage.setItem(SEEN_KEY, String(unlocked));
  }

  /** load — дашборд выбранного дня; устаревший ответ (сменили дату) отбрасывает по номеру запроса. */
  async function load(selected = date) {
    const requestSeq = ++requestId.current;
    try {
      const next = await api.dashboard(selected);
      if (requestSeq === requestId.current) {
        setError("");
        show(next);
      }
    } catch (reason) {
      if (requestSeq === requestId.current) setError(messageOf(reason, "Не удалось загрузить день"));
    }
  }

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<Dashboard>(`/api/dashboard/today?date=${date}`);
    if (saved) setData(saved);
    void load(date);
    /** reload — после досылки офлайн-очереди заново читает выбранный день. */
    const reload = () => void load(date);
    window.addEventListener(SYNCED_EVENT, reload);
    return () => window.removeEventListener(SYNCED_EVENT, reload);
  }, [date, active]);

  useEffect(() => {
    if (!addIntent) return;
    setSheet({ kind: "manual" });
    clearAddIntent();
  }, [addIntent]);

  /** changeWater — ±300 мл ручной гидратации за день и тост с дельтой. */
  async function changeWater(delta: number) {
    try {
      show(await api.water(date, delta));
      toast(`${delta > 0 ? "+" : "−"}${Math.abs(delta)} мл гидратации`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось изменить воду"));
    }
  }

  /** addManual — создаёт запись из формы «Вручную» и перезагружает день. */
  async function addManual(value: Nutrition) {
    await api.createEntry(toEntryDraft(value, date));
    setSheet(null);
    toast(`«${value.name}» добавлено`);
    await load(date);
  }

  /** saveEdit — сохраняет правку существующей записи. */
  async function saveEdit(entry: Entry, value: Nutrition) {
    await api.updateEntry(entry.id, toEntryDraft(value, date));
    setSheet(null);
    toast("Запись обновлена");
    await load(date);
  }

  /** applyDish — добавляет выбранное блюдо меню в журнал этого дня. */
  async function applyDish(dish: Preset) {
    try {
      await api.applyPreset(dish.id, date);
      setSheet(null);
      toast(`«${dish.name}» добавлено`);
      await load(date);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить блюдо"));
    }
  }

  /** remove — прячет запись и даёт 5 с на отмену, затем удаляет на сервере. */
  function remove(entry: Entry) {
    setSheet(null);
    setHiddenId(entry.id);
    deferDelete(
      `«${entry.item_name}» удалено`,
      async () => {
        await api.deleteEntry(entry.id, entry.consumed_date, entry.item_name);
        await load(date);
        setHiddenId(null);
      },
      () => setHiddenId(null),
    );
  }

  const isToday = date === todayKey();
  /** header — шапка журнала: дата, стрик и переход в настройки. */
  const header = (
    <header className="header">
      <div>
        <div className="date-nav">
          <button type="button" className="date-btn" aria-label="Предыдущий день" onClick={() => setDate(shiftDate(date, -1))}>‹</button>
          <button type="button" className="date-line" onClick={() => setDate(todayKey())}>
            {isToday ? `СЕГОДНЯ • ${dayMonth(date)}` : dayMonth(date)}
          </button>
          <button type="button" className="date-btn" aria-label="Следующий день" onClick={() => setDate(shiftDate(date, 1))}>›</button>
        </div>
        <div className="streak-badge">🔥 СТРИК БАЛАНСА: {data?.streak ?? 0} ДН.</div>
      </div>
      <button type="button" className="hero-card" onClick={() => goTo("analytics")}>
        <div className="hero-lvl">LVL {heroLevel(data?.best_streak ?? 0)}</div>
        <div className="hero-rank">{heroRank(data?.streak ?? 0)}</div>
      </button>
    </header>
  );

  if (!data) {
    return (
      <section>
        {header}
        {error ? <div className="detail-box error">{error}</div> : <div className="muted-center">Загрузка AnemoBook…</div>}
      </section>
    );
  }

  const visibleDay = withoutEntry(data, data.entries.find((entry) => entry.id === hiddenId));
  const goals = visibleDay.targets;
  const calorieLimit = goals.daily_calorie_target;
  const corridorMin = goals.calorie_corridor_min;
  const eatenHp = visibleDay.eaten_calories;
  const ratio = calorieLimit > 0 ? eatenHp / calorieLimit : 0;
  const color = balanceColor(eatenHp, calorieLimit, corridorMin);
  const corridorStart = calorieLimit > 0 ? Math.min(1, corridorMin / calorieLimit) : 1;
  const corridorAngle = corridorStart * 2 * Math.PI;
  const water = visibleDay.liquid_ml;
  const waterGoal = goals.daily_water_target_ml;
  const waterPct = waterGoal > 0 ? Math.round((water / waterGoal) * 100) : 0;
  const unlocked = unlockedCount(visibleDay.best_streak);
  const upcoming = visibleDay.streak < ACHIEVEMENT_COUNT ? achievement(visibleDay.streak + 1) : null;
  const dayClosed = date < todayKey() || (isToday && Number(nowTimeInZone().slice(0, 2)) >= DAY_CLOSES_AT_HOUR);

  let statusText = `До нормы: ${ru(Math.max(0, corridorMin - eatenHp))} HP`;
  if (eatenHp > calorieLimit) statusText = `Перебор: +${ru(eatenHp - calorieLimit)} HP`;
  else if (eatenHp >= corridorMin) statusText = "✨ Баланс в норме";

  /** limitBadge — «!» если жиры или углеводы уже выше цели. */
  const limitBadge = (amount: number, goal: number): Badge => (goal > 0 && amount > goal ? "alert" : null);
  /** minimumBadge — галочка, если белок/клетчатка набраны; после 21:00 при сильном недоборе ставит «!». */
  const minimumBadge = (amount: number, goal: number): Badge => {
    if (goal <= 0 || amount >= goal) return "ok";
    return dayClosed && amount < goal * CRITICAL_SHORTFALL ? "alert" : null;
  };
  const attrs = [
    { label: "Белки", amount: visibleDay.protein, goal: goals.protein_target_g, color: "var(--protein)", badge: minimumBadge(visibleDay.protein, goals.protein_target_g) },
    { label: "Жиры", amount: visibleDay.fat, goal: goals.fat_target_g, color: "var(--fat)", badge: limitBadge(visibleDay.fat, goals.fat_target_g) },
    { label: "Углеводы", amount: visibleDay.carbs, goal: goals.carbs_target_g, color: "var(--carb)", badge: limitBadge(visibleDay.carbs, goals.carbs_target_g) },
    { label: "Клетчатка", amount: visibleDay.fiber, goal: goals.fiber_target_g, color: "var(--fiber)", badge: minimumBadge(visibleDay.fiber, goals.fiber_target_g) },
  ];

  return (
    <section>
      {header}
      {error && <div className="detail-box error">{error}</div>}
      <div className="quick-actions">
        <button type="button" className="btn-primary" onClick={() => setSheet({ kind: "menu" })}>
          <Icon name="plus" size={16} /> Меню
        </button>
        <button type="button" className="btn-outline" onClick={() => setSheet({ kind: "manual" })}>
          <Icon name="plus" size={16} /> Вручную
        </button>
        <button type="button" className="icon-btn bordered" aria-label="Импорт JSON" title="Импорт JSON" onClick={() => openSettings("import")}>
          <Icon name="json" size={18} />
        </button>
      </div>

      <div className="core-section">
        <div className={`orb-wrap${flash ? " heal-flash" : ""}`} onAnimationEnd={() => setFlash(false)}>
          <div className="rune-ring-outer">
            <span className="rune-star top">✦</span>
            <span className="rune-star bot">✦</span>
          </div>
          <div className="rune-ring-inner" />
          <svg className="orb-svg" viewBox="0 0 180 180">
            <circle cx="90" cy="90" r={R} fill="#0f1218" stroke="rgba(168,134,84,0.35)" strokeWidth="2" />
            <circle cx="90" cy="90" r={R} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="8" />
            <circle
              cx="90"
              cy="90"
              r={R}
              fill="none"
              stroke="rgba(123,224,108,0.28)"
              strokeWidth="8"
              transform="rotate(-90 90 90)"
              strokeDasharray={`0 ${CIRC * corridorStart} ${CIRC * (1 - corridorStart)} ${CIRC}`}
            />
            <line
              x1={90 + (R - 7) * Math.sin(corridorAngle)}
              y1={90 - (R - 7) * Math.cos(corridorAngle)}
              x2={90 + (R + 7) * Math.sin(corridorAngle)}
              y2={90 - (R + 7) * Math.cos(corridorAngle)}
              stroke="#7be06c"
              strokeWidth="2"
              strokeLinecap="round"
            />
          </svg>
          <div
            className="hp-ring"
            style={{ background: eatenHp > calorieLimit ? OVER_COLOR : ringFill(ratio, corridorStart) }}
          />
          <div className="orb-center">
            <div className="hp-tag">ТЕКУЩЕЕ HP</div>
            <div className="hp-number" style={{ color }}>{ru(eatenHp)}</div>
            <div className="hp-sub">из {ru(calorieLimit)} HP</div>
            <div className="hp-dev">±{ru(visibleDay.calories_dev)}</div>
          </div>
        </div>

        <div className="status-pill">{statusText}</div>
        <div className="ring-legend">
          <span><i className="legend-swatch corridor" />коридор {ru(corridorMin)}–{ru(calorieLimit)} HP</span>
          <span>погрешность ±{ru(visibleDay.calories_dev)} HP</span>
        </div>

        <div className="water-box">
          <div className="water-top">
            <span className="water-title">💧 Гидратация</span>
            <span className="water-value">
              {ru(water)} <span>/ {ru(waterGoal)} мл</span>
            </span>
          </div>
          <div className="water-track">
            <div className="water-fill" style={{ width: `${Math.min(100, waterPct)}%` }} />
          </div>
          <div className="water-status">
            {water >= waterGoal ? <span className="done">✓ Цель выполнена!</span> : <span>Осталось: {ru(waterGoal - water)} мл</span>}
            <span>{waterPct}%</span>
          </div>
          <div className="water-btns">
            <button type="button" className="w-btn" disabled={visibleDay.water_extra_ml <= 0} onClick={() => void changeWater(-WATER_STEP)}>
              −{WATER_STEP} мл
            </button>
            <button type="button" className="w-btn" onClick={() => void changeWater(WATER_STEP)}>
              +{WATER_STEP} мл
            </button>
          </div>
          {visibleDay.drinks_ml > 0 && <div className="water-note">из напитков и еды: {ru(visibleDay.drinks_ml)} мл, налито вручную: {ru(visibleDay.water_extra_ml)} мл</div>}
        </div>
      </div>

      <div className="attrs-grid">
        {attrs.map((attr) => (
          <div key={attr.label} className="attr-card">
            <div className="attr-head">
              <span className="attr-title">{attr.label}</span>
              {attr.badge && <span className={`attr-badge ${attr.badge}`}>{attr.badge === "ok" ? "✓" : "!"}</span>}
            </div>
            <div className="attr-val">
              {ru(attr.amount)} <span>/ {attr.goal} г</span>
            </div>
            <div className="attr-bar">
              <div
                className="attr-fill"
                style={{
                  width: `${attr.goal > 0 ? Math.min(100, (attr.amount / attr.goal) * 100) : 0}%`,
                  background: attr.badge === "alert" ? "var(--danger)" : attr.color,
                }}
              />
            </div>
          </div>
        ))}
      </div>

      <button type="button" className="ach-strip" onClick={() => goTo("analytics")}>
        <div>
          <div className="ach-strip-title">🏆 Ачивки баланса · {unlocked} из {ACHIEVEMENT_COUNT}</div>
          <div className="ach-strip-sub">
            {upcoming ? `Следующая: ${upcoming.title} — ${upcoming.desc}` : "Все 365 дней открыты"}
            {visibleDay.best_streak > visibleDay.streak ? ` • рекорд ${daysLabel(visibleDay.best_streak)}` : ""}
          </div>
        </div>
        <span style={{ color: "var(--gold)", fontSize: 12 }}>Открыть ›</span>
      </button>

      <div className="section-head">
        <h2 className="section-title">Провизия дня</h2>
      </div>
      <div className="card-list">
        {visibleDay.entries.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Записей за этот день нет</div>
          </div>
        )}
        {visibleDay.entries.map((entry) => (
          <div key={entry.id} className={`item-card tappable${entry.entry_type === "drink" ? " drink" : ""}`}>
            <button type="button" className="item-open" onClick={() => setSheet({ kind: "edit", entry })}>
              <ProductThumb name={entry.item_name} type={entry.entry_type} />
              <div className="item-main">
                <div className="item-name">{entry.item_name}</div>
                <div className="item-meta">
                  {formatTime(entry.recorded_at)}
                  {entry.amount_text ? ` • ${entry.amount_text}` : ""}
                </div>
                <div className="item-meta">
                  {ru(entry.calories)} HP <span className="dev-tag">±{ru(entry.calories_dev)}</span> • Б {ru(entry.protein, 1)} · Ж {ru(entry.fat, 1)} · У{" "}
                  {ru(entry.carbs, 1)} · Кл {ru(entry.fiber, 1)}
                  {entry.water_ml > 0 && ` • 💧 ${ru(entry.water_ml)} мл`}
                </div>
              </div>
            </button>
            <button type="button" className="icon-btn item-delete" aria-label={`Удалить «${entry.item_name}»`} onClick={() => remove(entry)}>
              <Icon name="trash" size={16} />
            </button>
          </div>
        ))}
      </div>

      {sheet?.kind === "menu" && (
        <MenuPicker
          onClose={() => setSheet(null)}
          onPick={(dish) => void applyDish(dish)}
          onManage={() => goTo("menu")}
        />
      )}
      {sheet?.kind === "manual" && (
        <Sheet title={`Новая запись · ${dayMonth(date)}`} onClose={() => setSheet(null)}>
          <NutritionForm initial={{ time: isToday ? nowTimeInZone() : "12:00" }} withTime submitLabel="Добавить" onSubmit={addManual} />
        </Sheet>
      )}
      {sheet?.kind === "edit" && (
        <Sheet title="Редактировать запись" onClose={() => setSheet(null)}>
          <NutritionForm
            initial={{ ...sheet.entry, name: sheet.entry.item_name, time: formatTime(sheet.entry.recorded_at) }}
            withTime
            submitLabel="Сохранить"
            onSubmit={(value) => saveEdit(sheet.entry, value)}
            onDelete={() => remove(sheet.entry)}
            deleteLabel="Удалить запись"
          />
        </Sheet>
      )}
    </section>
  );
}

type PickerProps = { onClose: () => void; onPick: (dish: Preset) => void; onManage: () => void };

/** MenuPicker — шторка «Добавить из меню»: поиск по блюдам. Продукты открываются отдельно на вкладке меню. */
function MenuPicker({ onClose, onPick, onManage }: PickerProps) {
  const [dishes, setDishes] = useState<Preset[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api.presets().then(
      (saved) => setDishes(saved.presets),
      (reason) => setError(messageOf(reason, "Не удалось загрузить меню")),
    );
  }, []);

  const needle = query.trim().toLowerCase();
  /** shown — блюда, чьё название подходит под поиск в шторке добавления. */
  const shown = (dishes ?? []).filter((dish) => dish.name.toLowerCase().includes(needle));

  /** row — карточка блюда в списке выбора. */
  const row = (dish: Preset) => (
    <button key={dish.id} type="button" className="item-card tappable" onClick={() => onPick(dish)}>
      <ProductThumb name={dish.name} type={dish.entry_type} />
      <div className="item-main">
        <div className="item-name">{dish.name}</div>
        <div className="item-meta">
          {dish.amount_text ? `${dish.amount_text} • ` : ""}
          {ru(dish.calories)} HP • Б {ru(dish.protein, 1)} · Ж {ru(dish.fat, 1)} · У {ru(dish.carbs, 1)} · Кл {ru(dish.fiber, 1)}
        </div>
      </div>
      <span className="item-chevron"><Icon name="plus" size={16} /></span>
    </button>
  );

  return (
    <Sheet title="Добавить из меню" onClose={onClose}>
      <label className="search-field">
        <Icon name="search" size={16} />
        <input className="form-input" placeholder="Поиск по меню" value={query} onChange={(event) => setQuery(event.target.value)} />
      </label>
      {error && <div className="detail-box error">{error}</div>}
      {dishes === null && !error && <div className="item-meta">Загрузка…</div>}
      {dishes !== null && dishes.length === 0 && (
        <div className="empty-inline">
          <div className="item-meta">В меню пока нет блюд. Их можно создать на вкладке «Меню» или сохранить из карточки продукта.</div>
          <button type="button" className="btn-outline" onClick={onManage}>Открыть меню</button>
        </div>
      )}
      <div className="card-list">{shown.map((dish) => row(dish))}</div>
      {dishes !== null && dishes.length > 0 && shown.length === 0 && <div className="item-meta">Ничего не найдено</div>}
    </Sheet>
  );
}
