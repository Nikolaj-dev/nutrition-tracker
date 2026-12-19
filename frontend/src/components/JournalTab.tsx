import { useEffect, useRef, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { formatTime, iconFor, ru, shiftDate, todayKey } from "../format";
import { achievementsDone, balanceColor, heroLevel, heroRank } from "../game";
import type { Dashboard } from "../types";

const CIRC = 2 * Math.PI * 70;
const WATER_STEP = 300;

export function JournalTab({ date, setDate, goTo, toast }: Shared) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState(false);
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
  }, [date]);

  async function changeWater(delta: number) {
    try {
      show(await api.water(date, delta));
      toast(`${delta > 0 ? "+" : ""}${delta} мл гидратации`);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось изменить воду"));
    }
  }

  async function remove(id: string) {
    try {
      await api.deleteEntry(id);
      toast("Запись удалена");
      await load(date);
    } catch (reason) {
      toast(messageOf(reason, "Не удалось удалить запись"));
    }
  }

  const header = (
    <header className="header">
      <div>
        <div className="date-nav">
          <button type="button" className="date-btn" onClick={() => setDate(shiftDate(date, -1))}>‹</button>
          <button type="button" className="date-line" onClick={() => setDate(todayKey())}>
            {date === todayKey() ? `СЕГОДНЯ • ${date}` : date}
          </button>
          <button type="button" className="date-btn" onClick={() => setDate(shiftDate(date, 1))}>›</button>
        </div>
        <div className="streak-badge">🔥 СТРИК БАЛАНСА: {data?.streak ?? 0} ДН.</div>
      </div>
      <button type="button" className="hero-card" onClick={() => goTo("analytics")}>
        <div className="hero-lvl">LVL {heroLevel(data?.streak ?? 0)}</div>
        <div className="hero-rank">{heroRank(data?.streak ?? 0)}</div>
      </button>
    </header>
  );

  if (!data) {
    return (
      <section>
        {header}
        {error ? <div className="detail-box error">{error}</div> : <div className="muted-center">Загрузка хроник…</div>}
      </section>
    );
  }

  const goals = data.targets;
  const kcal = goals.daily_calorie_target;
  const kcalMin = goals.calorie_corridor_min;
  const hp = data.eaten_calories;
  const ratio = kcal > 0 ? hp / kcal : 0;
  const color = balanceColor(hp, kcal);
  const fillWidth = `${Math.min(100, ratio * 100)}%`;
  const corridorLeft = kcal > 0 ? Math.min(100, (kcalMin / kcal) * 100) : 100;
  const water = data.liquid_ml;
  const waterGoal = goals.daily_water_target_ml;
  const waterPct = waterGoal > 0 ? Math.round((water / waterGoal) * 100) : 0;
  const done = achievementsDone(data.streak);

  let pill = `До нормы: ${ru(kcalMin - hp)} HP`;
  if (hp > kcal) pill = `Перебор: +${ru(hp - kcal)} HP (выше ${ru(kcal)})`;
  else if (hp >= kcalMin) pill = `✨ Баланс в норме (${ru(kcalMin)} – ${ru(kcal)} HP)`;

  const attrs = [
    { label: "БЕЛОК", val: data.protein, goal: goals.protein_target_g, color: "var(--protein)" },
    { label: "ЖИР", val: data.fat, goal: goals.fat_target_g, color: "var(--fat)" },
    { label: "УГЛЕВОДЫ", val: data.carbs, goal: goals.carbs_target_g, color: "var(--carb)" },
    { label: "КЛЕТЧАТКА", val: data.fiber, goal: goals.fiber_target_g, color: "var(--fiber)" },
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
            <defs>
              <linearGradient id="hpGrad" x1="0%" y1="100%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#a82328" />
                <stop offset="45%" stopColor="#e06a3b" />
                <stop offset="78%" stopColor="#e5b832" />
                <stop offset="100%" stopColor="#7be06c" />
              </linearGradient>
            </defs>
            <circle cx="90" cy="90" r="70" fill="#0f1218" stroke="rgba(168,134,84,0.35)" strokeWidth="2" />
            <circle cx="90" cy="90" r="70" fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="8" />
            <circle
              id="orb-arc"
              cx="90"
              cy="90"
              r="70"
              fill="none"
              stroke={hp > kcal ? "#c94a3d" : "url(#hpGrad)"}
              strokeWidth="8"
              strokeLinecap="round"
              transform="rotate(-90 90 90)"
              strokeDasharray={CIRC}
              strokeDashoffset={CIRC * (1 - Math.min(1, ratio))}
            />
          </svg>
          <div className="orb-center">
            <div className="hp-tag">ТЕКУЩЕЕ HP</div>
            <div className="hp-number" style={{ color }}>{ru(hp)}</div>
            <div className="hp-sub">из {ru(kcal)} HP</div>
          </div>
        </div>

        <div className="status-pill">{pill}</div>

        <div className="hp-linear-wrap">
          <div className="hp-linear-head">
            <span>0 HP</span>
            <span>±{ru(data.calories_dev)} HP</span>
            <span>{ru(kcal)} HP</span>
          </div>
          <div className="hp-linear-track">
            <div className="hp-ghost-fill" style={{ width: fillWidth }} />
            <div className="hp-main-fill" style={{ width: fillWidth, background: color }} />
            <div
              className="hp-corridor-mark"
              style={{ left: `${corridorLeft}%`, width: `${100 - corridorLeft}%` }}
              title={`Норма: ${ru(kcalMin)}–${ru(kcal)} HP`}
            />
          </div>
        </div>

        <div className="water-box">
          <div className="water-top">
            <div className="water-title">💧 Гидратация: <span>{ru(water)} / {ru(waterGoal)} мл</span></div>
            <div className="water-btns">
              <button type="button" className="w-btn" disabled={data.water_extra_ml <= 0} onClick={() => void changeWater(-WATER_STEP)}>
                -{WATER_STEP}
              </button>
              <button type="button" className="w-btn" onClick={() => void changeWater(WATER_STEP)}>+{WATER_STEP} мл</button>
            </div>
          </div>
          <div className="water-track">
            <div className="water-fill" style={{ width: `${Math.min(100, waterPct)}%` }} />
          </div>
          <div className="water-status">
            {water >= waterGoal ? <span className="done">✓ Цель выполнена!</span> : <span>Осталось: {ru(waterGoal - water)} мл</span>}
            <span>{waterPct}%</span>
          </div>
        </div>
      </div>

      <div className="attrs-grid">
        {attrs.map((attr) => {
          const ok = attr.val >= attr.goal;
          return (
            <div key={attr.label} className="attr-card">
              <div className="attr-head">
                <span className="attr-title">{attr.label}</span>
                <span className={`attr-badge ${ok ? "ok" : "alert"}`}>{ok ? "✓" : "!"}</span>
              </div>
              <div className="attr-val">
                {ru(attr.val)} <span>/ {attr.goal}г</span>
              </div>
              <div className="attr-bar">
                <div className="attr-fill" style={{ width: `${Math.min(100, (attr.val / attr.goal) * 100)}%`, background: attr.color }} />
              </div>
            </div>
          );
        })}
      </div>

      <button type="button" className="ach-strip" onClick={() => goTo("analytics")}>
        <div>
          <div className="ach-strip-title">🏆 Ачивки баланса (1–4 дня)</div>
          <div className="ach-strip-sub">Открыто {done} из 4 • Стрик: {data.streak} дн.</div>
        </div>
        <span style={{ color: "var(--gold)", fontSize: 12 }}>Открыть ›</span>
      </button>

      <div className="section-head">
        <h2 className="section-title">Провизия дня</h2>
        <button type="button" className="btn-sm" onClick={() => goTo("import")}>+ JSON</button>
      </div>
      <div className="card-list">
        {data.entries.length === 0 && (
          <div className="item-card">
            <div className="item-meta">Записей за этот день нет</div>
          </div>
        )}
        {data.entries.map((entry) => (
          <div key={entry.id} className={`item-card${entry.entry_type === "drink" ? " drink" : ""}`}>
            <div>
              <div className="item-name">{iconFor(entry.item_name, entry.entry_type)} {entry.item_name}</div>
              <div className="item-meta">
                {formatTime(entry.recorded_at)}
                {entry.amount_text ? ` • ${entry.amount_text}` : ""}
              </div>
              <div className="item-meta">
                {ru(entry.calories)} HP <span className="dev-tag">(±{ru(entry.calories_dev)})</span> • Б:{ru(entry.protein, 1)} Ж:{ru(entry.fat, 1)} У:
                {ru(entry.carbs, 1)} Кл:{ru(entry.fiber, 1)}
              </div>
            </div>
            <button type="button" className="btn-sm danger" aria-label="Удалить запись" onClick={() => void remove(entry.id)}>✕</button>
          </div>
        ))}
      </div>
    </section>
  );
}
