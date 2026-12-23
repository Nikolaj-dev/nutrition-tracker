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

/** ringSegments — куски кольца HP: доли [начало, длина] круга до текущего прогресса, чтобы каждый кусок красился своим цветом. */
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
export function JournalTab({ date, setDate, goTo, openSettings, toast, deferDelete, addIntent, clearAddIntent }: Props) {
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
    void load(date);
    /** reload — после досылки офлайн-очереди заново читает выбранный день. */
    const reload = () => void load(date);
    window.addEventListener(SYNCED_EVENT, reload);
    return () => window.removeEventListener(SYNCED_EVENT, reload);
  }, [date]);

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

  /** applyPreset — добавляет выбранный пресет в журнал этого дня. */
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

  /** addFood — добавляет продукт из истории журнала в текущий день. */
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
            {eatenHp > calorieLimit ? (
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
      <div className="quick-actions">
        <button type="button" className="btn-primary" onClick={() => setSheet({ kind: "preset" })}>
          <Icon name="plus" size={16} /> Пресет
        </button>
        <button type="button" className="btn-outline" onClick={() => setSheet({ kind: "manual" })}>
          <Icon name="plus" size={16} /> Вручную
        </button>
        <button type="button" className="icon-btn bordered" aria-label="Импорт JSON" title="Импорт JSON" onClick={() => openSettings("import")}>
          <Icon name="json" size={18} />
        </button>
      </div>
      <div className="card-list">
        {visibleDay.entries.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Записей за этот день нет</div>
          </div>
        )}
        {visibleDay.entries.map((entry) => (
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

/** PresetPicker — шторка «Добавить из пресетов»: поиск по своим пресетам и продуктам журнала. */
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
  /** matches — имя содержит поисковую строку без учёта регистра. */
  const matches = (name: string) => name.toLowerCase().includes(needle);
  /** shownPresets — пресеты, чьё название подходит под поиск в шторке добавления. */
  const shownPresets = (presets ?? []).filter((preset) => matches(preset.name));
  /** shownFoods — продукты из журнала, чьё название подходит под тот же поиск. */
  const shownFoods = foods.filter((food) => matches(food.name));
  const nothing = presets !== null && presets.length === 0 && foods.length === 0;

  /** row — карточка пресета или продукта в списке выбора. */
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
