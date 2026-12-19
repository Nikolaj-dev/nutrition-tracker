import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { firstWeekday, monthDays, ru, shiftMonth } from "../format";
import { ACHIEVEMENTS, balanceColor } from "../game";
import type { Dashboard, History, Month } from "../types";

const DOWS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

type Props = Shared & { range: 7 | 30; setRange: (range: 7 | 30) => void };

export function AnalyticsTab({ date, setDate, calMonth, setCalMonth, range, setRange }: Props) {
  const [history, setHistory] = useState<History | null>(null);
  const [month, setMonth] = useState<Month | null>(null);
  const [day, setDay] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.history(range).then(setHistory, (reason) => setError(messageOf(reason, "Не удалось загрузить аналитику")));
  }, [range]);

  useEffect(() => {
    api.month(calMonth).then(setMonth, (reason) => setError(messageOf(reason, "Не удалось загрузить календарь")));
  }, [calMonth]);

  useEffect(() => {
    api.dashboard(date).then(setDay, (reason) => setError(messageOf(reason, "Не удалось загрузить день")));
  }, [date]);

  const kcal = history?.target ?? day?.targets.daily_calorie_target ?? 0;
  const points = history?.points ?? [];
  const maxVal = Math.max(2600, kcal, ...points.map((point) => point.calories));
  const maxWater = Math.max(history?.water_target_ml ?? 0, ...points.map((point) => point.liquid_ml), 1);
  const byDay = new Map((month?.days ?? []).map((item) => [item.date, item]));
  const streak = day?.streak ?? 0;
  const trackWidth = range === 30 ? `${30 * 32}px` : "100%";

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Аналитика HP и баланс</h2></div>
      {error && <div className="detail-box error">{error}</div>}

      <div className="seg-row">
        {([7, 30] as const).map((value) => (
          <button key={value} type="button" className={`seg-btn${range === value ? " active" : ""}`} onClick={() => setRange(value)}>
            {value} дней
          </button>
        ))}
      </div>

      <div className="stats-grid">
        <Stat label={`Среднее HP (${range}д)`} value={history ? ru(history.average_calories) : "—"} />
        <Stat label="Дней в норме" value={history ? `${history.norm_days} / ${range}` : "—"} />
        <Stat label="Погрешность дня" value={day ? `±${ru(day.calories_dev)}` : "—"} />
        <Stat label="Накоплено ±" value={history ? `±${ru(history.cumulative_dev)}` : "—"} />
        <Stat
          label="Накопленный дефицит"
          value={history ? `${ru(history.cumulative_deficit_kcal)} · ${ru(history.fat_equivalent_kg, 2)} кг` : "—"}
        />
        <Stat label="Дней в зелёной зоне" value={history ? `${ru(history.green_days_percent)}%` : "—"} />
      </div>

      <div className="chart-box">
        <div className="bars-scroll">
          <div className="bars-track" style={{ width: trackWidth }}>
            <div className="goal-line" style={{ bottom: `${(kcal / maxVal) * 100}%` }} />
            {points.map((point) => (
              <button
                key={point.date}
                type="button"
                className={`bar-col ${point.date === date ? "active" : "dimmed"}`}
                onClick={() => setDate(point.date)}
              >
                <div className="bar-val">{ru(point.calories)}</div>
                <div className="bar-rect" style={{ height: `${Math.max(4, (point.calories / maxVal) * 100)}%`, background: balanceColor(point.calories, kcal) }} />
                <div className="bar-lbl">{point.date.slice(8)}</div>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="chart-box">
        <div className="cal-title" style={{ marginBottom: 6 }}>💧 Гидратация, мл</div>
        <div className="bars-scroll">
          <div className="bars-track" style={{ width: trackWidth, height: 110 }}>
            {history && <div className="goal-line" style={{ bottom: `${(history.water_target_ml / maxWater) * 100}%`, borderTopColor: "rgba(74,163,255,0.7)" }} />}
            {points.map((point) => (
              <button
                key={point.date}
                type="button"
                className={`bar-col ${point.date === date ? "active" : "dimmed"}`}
                onClick={() => setDate(point.date)}
              >
                <div className="bar-val">{point.liquid_ml ? ru(point.liquid_ml) : ""}</div>
                <div className="bar-rect" style={{ height: `${Math.max(4, (point.liquid_ml / maxWater) * 100)}%`, background: "var(--water)" }} />
                <div className="bar-lbl">{point.date.slice(8)}</div>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="cal-box">
        <div className="cal-head">
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, -1))}>‹</button>
          <div className="cal-title">{calMonth}</div>
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, 1))}>›</button>
        </div>
        <div className="cal-grid">
          {DOWS.map((dow) => <div key={dow} className="cal-dow">{dow}</div>)}
          {Array.from({ length: firstWeekday(calMonth) }, (_, index) => <div key={`e${index}`} className="cal-cell empty" />)}
          {monthDays(calMonth).map((key) => {
            const info = byDay.get(key);
            const classes = ["cal-cell", key === date ? "selected" : "", info?.in_norm ? "norm" : ""].filter(Boolean).join(" ");
            return (
              <div key={key} className={classes} onClick={() => setDate(key)}>
                <span>{Number(key.slice(8))}</span>
                <span className="cal-sub">{info && info.calories ? `${Math.round(info.calories / 100) / 10}k` : "—"}</span>
              </div>
            );
          })}
        </div>
      </div>

      {day && (
        <div className="detail-box">
          <b>День {day.date}</b> (факт / норма):
          <br />
          HP: <b>{ru(day.eaten_calories)} / {ru(day.targets.daily_calorie_target)}</b> (±{ru(day.calories_dev)}) • Белки:{" "}
          <b>{ru(day.protein)} / {day.targets.protein_target_g} г</b> • Жиры: <b>{ru(day.fat)} / {day.targets.fat_target_g} г</b> • Углеводы:{" "}
          <b>{ru(day.carbs)} / {day.targets.carbs_target_g} г</b> • Клетчатка: <b>{ru(day.fiber)} / {day.targets.fiber_target_g} г</b> • Жидкость:{" "}
          <b>{ru(day.liquid_ml)} / {ru(day.targets.daily_water_target_ml)} мл</b>
        </div>
      )}

      <div className="section-head"><h2 className="section-title">Ачивки баланса</h2></div>
      <div className="ach-grid">
        {ACHIEVEMENTS.map((item) => {
          const done = streak >= item.n;
          return (
            <div key={item.n} className={`ach-card${done ? " done" : ""}`}>
              <div className="ach-name">{item.title}</div>
              <div className="ach-desc">{item.desc}</div>
              <div className="ach-state">{done ? "✓ Выполнено" : "В процессе"}</div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat-card">
      <div className="stat-lbl">{label}</div>
      <div className="stat-val">{value}</div>
    </div>
  );
}
