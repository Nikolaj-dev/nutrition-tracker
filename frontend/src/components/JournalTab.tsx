import { useEffect, useRef, useState } from "react";
import type { Shared } from "../App";
import { api, isDevMode, messageOf } from "../api";
import { OVER_COLOR, dayMonth, formatTime, hpColor, nowTimeInZone, ru, shiftDate, todayKey, zonedIso } from "../format";
import { ACHIEVEMENT_COUNT, achievement, balanceColor, daysLabel, heroLevel, heroRank, unlockedCount } from "../game";
import { entryFromFood } from "../foods";
import { SYNCED_EVENT } from "../offline";
import type { Dashboard, Entry, EntryDraft, JournalFood, Preset, PresetDraft } from "../types";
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

const RING_SEGMENTS = 72;

/** [start, length] fractions of the circle up to the progress, so each piece can take its own colour. */
function ringSegments(ratio: number): [number, number][] {
  const end = Math.max(0, Math.min(1, ratio));
  const step = 1 / RING_SEGMENTS;
  const pieces: [number, number][] = [];
  for (let start = 0; start < end - 1e-9; start += step) pieces.push([start, Math.min(step, end - start)]);
  return pieces;
}

type SheetState = { kind: "preset" } | { kind: "manual" } | { kind: "edit"; entry: Entry } | null;
type Props = Shared & { addIntent: boolean; clearAddIntent: () => void };
type Badge = "ok" | "alert" | null;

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

export function JournalTab({ date, setDate, goTo, openSettings, toast, deferDelete, addIntent, clearAddIntent }: Props) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState(false);
  const [sheet, setSheet] = useState<SheetState>(null);
  const [hiddenId, setHiddenId] = useState<string | null>(null);
  const previous = useRef<{ date: string; hp: number } | null>(null);
  const requestId = useRef(0);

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

  function announce(unlocked: number) {
    if (isDevMode()) return;
    const seen = localStorage.getItem(SEEN_KEY);
    if (seen !== null && unlocked > Number(seen)) toast(`🏆 Новая ачивка: ${achievement(unlocked).title}`);
    if (seen === null || unlocked > Number(seen)) localStorage.setItem(SEEN_KEY, String(unlocked));
  }

  async function load(selected = date) {
    const id = ++requestId.current;
    try {
      const next = await api.dashboard(selected);
      if (id === requestId.current) {
        setError("");
        show(next);
      }
    } catch (reason) {
      if (id === requestId.current) setError(messageOf(reason, "Не удалось загрузить день"));
    }
  }

  useEffect(() => {
    void load(date);
    const reload = () => void load(date);
    window.addEventListener(SYNCED_EVENT, reload);
    return () => window.removeEventListener(SYNCED_EVENT, reload);
  }, [date]);

  useEffect(() => {
    if (!addIntent) return;
    setSheet({ kind: "manual" });
    clearAddIntent();
  }, [addIntent]);

  async function changeWater(delta: number) {
    try {
      show(await api.water(date, delta));
      toast(`${delta > 0 ? "+" : "−"}${Math.abs(delta)} мл гидратации`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось изменить воду"));
    }
  }

  async function addManual(value: Nutrition) {
    await api.createEntry(toEntryDraft(value, date));
    setSheet(null);
    toast(`«${value.name}» добавлено`);
    await load(date);
  }

  async function saveEdit(entry: Entry, value: Nutrition) {
    await api.updateEntry(entry.id, toEntryDraft(value, date));
    setSheet(null);
    toast("Запись обновлена");
    await load(date);
  }

  async function applyPreset(preset: Preset) {
    try {
      await api.applyPreset(preset.id, date);
      setSheet(null);
      toast(`«${preset.name}» добавлено`);
      await load(date);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось применить пресет"));
    }
  }

  async function addFood(food: JournalFood) {
    try {
      await api.createEntry(entryFromFood(food, date));
      setSheet(null);
      toast(`«${food.name}» добавлено`);
      await load(date);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось добавить"));
    }
  }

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
  const header = (
    <header className="header">
      <div>
        <div className="date-nav">
          <button type="button" className="date-btn" onClick={() => setDate(shiftDate(date, -1))}>‹</button>
          <button type="button" className="date-line" onClick={() => setDate(todayKey())}>
            {isToday ? `СЕГОДНЯ • ${dayMonth(date)}` : dayMonth(date)}
          </button>
          <button type="button" className="date-btn" onClick={() => setDate(shiftDate(date, 1))}>›</button>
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

  const view = withoutEntry(data, data.entries.find((entry) => entry.id === hiddenId));
  const goals = view.targets;
  const kcal = goals.daily_calorie_target;
  const kcalMin = goals.calorie_corridor_min;
  const hp = view.eaten_calories;
  const ratio = kcal > 0 ? hp / kcal : 0;
  const color = balanceColor(hp, kcal, kcalMin);
  const corridorStart = kcal > 0 ? Math.min(1, kcalMin / kcal) : 1;
  const corridorAngle = corridorStart * 2 * Math.PI;
  const water = view.liquid_ml;
  const waterGoal = goals.daily_water_target_ml;
  const waterPct = waterGoal > 0 ? Math.round((water / waterGoal) * 100) : 0;
  const unlocked = unlockedCount(view.best_streak);
  const upcoming = view.streak < ACHIEVEMENT_COUNT ? achievement(view.streak + 1) : null;
  const dayClosed = date < todayKey() || (isToday && Number(nowTimeInZone().slice(0, 2)) >= DAY_CLOSES_AT_HOUR);

  let pill = `До нормы: ${ru(Math.max(0, kcalMin - hp))} HP`;
  if (hp > kcal) pill = `Перебор: +${ru(hp - kcal)} HP`;
  else if (hp >= kcalMin) pill = "✨ Баланс в норме";

  const limitBadge = (val: number, goal: number): Badge => (goal > 0 && val > goal ? "alert" : null);
  const minimumBadge = (val: number, goal: number): Badge => {
    if (goal <= 0 || val >= goal) return "ok";
    return dayClosed && val < goal * CRITICAL_SHORTFALL ? "alert" : null;
  };
  const attrs = [
    { label: "Белки", val: view.protein, goal: goals.protein_target_g, color: "var(--protein)", badge: minimumBadge(view.protein, goals.protein_target_g) },
    { label: "Жиры", val: view.fat, goal: goals.fat_target_g, color: "var(--fat)", badge: limitBadge(view.fat, goals.fat_target_g) },
    { label: "Углеводы", val: view.carbs, goal: goals.carbs_target_g, color: "var(--carb)", badge: limitBadge(view.carbs, goals.carbs_target_g) },
    { label: "Клетчатка", val: view.fiber, goal: goals.fiber_target_g, color: "var(--fiber)", badge: minimumBadge(view.fiber, goals.fiber_target_g) },
  ];

  return (
    <section>
      {header}
      {error && <div className="detail-box error">{error}</div>}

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
            {hp > kcal ? (
              <circle cx="90" cy="90" r={R} fill="none" stroke={OVER_COLOR} strokeWidth="8" />
            ) : (
              ringSegments(ratio).map(([start, length]) => (
                <circle
                  key={start}
                  cx="90"
                  cy="90"
                  r={R}
                  fill="none"
                  stroke={hpColor(start + length / 2, corridorStart)}
                  strokeWidth="8"
                  transform="rotate(-90 90 90)"
                  strokeDasharray={`${CIRC * length + 0.6} ${CIRC}`}
                  strokeDashoffset={-CIRC * start}
                />
              ))
            )}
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
          <div className="orb-center">
            <div className="hp-tag">ТЕКУЩЕЕ HP</div>
            <div className="hp-number" style={{ color }}>{ru(hp)}</div>
            <div className="hp-sub">из {ru(kcal)} HP</div>
            <div className="hp-dev">±{ru(view.calories_dev)}</div>
          </div>
        </div>

        <div className="status-pill">{pill}</div>
        <div className="ring-legend">
          <span><i className="legend-swatch corridor" />коридор {ru(kcalMin)}–{ru(kcal)} HP</span>
          <span>погрешность ±{ru(view.calories_dev)} HP</span>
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
            <button type="button" className="w-btn" disabled={view.water_extra_ml <= 0} onClick={() => void changeWater(-WATER_STEP)}>
              −{WATER_STEP} мл
            </button>
            <button type="button" className="w-btn" onClick={() => void changeWater(WATER_STEP)}>
              +{WATER_STEP} мл
            </button>
          </div>
          {view.drinks_ml > 0 && <div className="water-note">из напитков и еды: {ru(view.drinks_ml)} мл, налито вручную: {ru(view.water_extra_ml)} мл</div>}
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
              {ru(attr.val)} <span>/ {attr.goal} г</span>
            </div>
            <div className="attr-bar">
              <div
                className="attr-fill"
                style={{
                  width: `${attr.goal > 0 ? Math.min(100, (attr.val / attr.goal) * 100) : 0}%`,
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
            {view.best_streak > view.streak ? ` • рекорд ${daysLabel(view.best_streak)}` : ""}
          </div>
        </div>
        <span style={{ color: "var(--gold)", fontSize: 12 }}>Открыть ›</span>
      </button>

      <div className="section-head">
        <h2 className="section-title">Провизия дня</h2>
      </div>
      <div className="quick-actions">
        <button type="button" className="btn-primary" onClick={() => setSheet({ kind: "preset" })}>
          <Icon name="plus" size={16} /> Пресет
        </button>
        <button type="button" className="btn-outline" onClick={() => setSheet({ kind: "manual" })}>
          <Icon name="plus" size={16} /> Вручную
        </button>
        <button type="button" className="icon-btn bordered" aria-label="Чат с Gemini" title="Чат с Gemini" onClick={() => goTo("chat")}>
          <Icon name="chat" size={18} />
        </button>
        <button type="button" className="icon-btn bordered" aria-label="Импорт JSON" title="Импорт JSON" onClick={() => openSettings("import")}>
          <Icon name="json" size={18} />
        </button>
      </div>
      <div className="card-list">
        {view.entries.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Записей за этот день нет</div>
          </div>
        )}
        {view.entries.map((entry) => (
          <button
            key={entry.id}
            type="button"
            className={`item-card tappable${entry.entry_type === "drink" ? " drink" : ""}`}
            onClick={() => setSheet({ kind: "edit", entry })}
          >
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
            <span className="item-chevron"><Icon name="chevron" size={16} /></span>
          </button>
        ))}
      </div>

      {sheet?.kind === "preset" && (
        <PresetPicker
          onClose={() => setSheet(null)}
          onPick={(preset) => void applyPreset(preset)}
          onPickFood={(food) => void addFood(food)}
          onManage={() => goTo("presets")}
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

type PickerProps = { onClose: () => void; onPick: (preset: Preset) => void; onPickFood: (food: JournalFood) => void; onManage: () => void };

function PresetPicker({ onClose, onPick, onPickFood, onManage }: PickerProps) {
  const [presets, setPresets] = useState<Preset[] | null>(null);
  const [foods, setFoods] = useState<JournalFood[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.presets(), api.journalFoods()]).then(
      ([saved, journal]) => {
        setPresets(saved.presets);
        setFoods(journal.items);
      },
      (reason) => setError(messageOf(reason, "Не удалось загрузить пресеты")),
    );
  }, []);

  const needle = query.trim().toLowerCase();
  const matches = (name: string) => name.toLowerCase().includes(needle);
  const shownPresets = (presets ?? []).filter((preset) => matches(preset.name));
  const shownFoods = foods.filter((food) => matches(food.name));
  const nothing = presets !== null && presets.length === 0 && foods.length === 0;

  const row = (key: string, food: PresetDraft, onClick: () => void, note?: string) => (
    <button key={key} type="button" className="item-card tappable" onClick={onClick}>
      <ProductThumb name={food.name} type={food.entry_type} />
      <div className="item-main">
        <div className="item-name">{food.name}</div>
        <div className="item-meta">
          {food.amount_text ? `${food.amount_text} • ` : ""}
          {ru(food.calories)} HP • Б {ru(food.protein, 1)} · Ж {ru(food.fat, 1)} · У {ru(food.carbs, 1)} · Кл {ru(food.fiber, 1)}
        </div>
        {note && <div className="item-meta subtle">{note}</div>}
      </div>
      <span className="item-chevron"><Icon name="plus" size={16} /></span>
    </button>
  );

  return (
    <Sheet title="Добавить из пресетов" onClose={onClose}>
      <label className="search-field">
        <Icon name="search" size={16} />
        <input className="form-input" placeholder="Поиск по пресетам и журналу" value={query} onChange={(event) => setQuery(event.target.value)} />
      </label>
      {error && <div className="detail-box error">{error}</div>}
      {presets === null && !error && <div className="item-meta">Загрузка…</div>}
      {nothing && (
        <div className="empty-inline">
          <div className="item-meta">Пресетов пока нет — они появятся из журнала автоматически.</div>
          <button type="button" className="btn-outline" onClick={onManage}>Создать пресет</button>
        </div>
      )}
      {shownPresets.length > 0 && <div className="group-title">Мои пресеты</div>}
      <div className="card-list">{shownPresets.map((preset) => row(`p${preset.id}`, preset, () => onPick(preset)))}</div>
      {shownFoods.length > 0 && <div className="group-title">Из журнала</div>}
      <div className="card-list">
        {shownFoods.map((food) => row(food.key, food, () => onPickFood(food), food.uses > 1 ? `×${food.uses} · последний раз ${dayMonth(food.last_date)}` : undefined))}
      </div>
      {presets !== null && !nothing && shownPresets.length === 0 && shownFoods.length === 0 && <div className="item-meta">Ничего не найдено</div>}
    </Sheet>
  );
}
