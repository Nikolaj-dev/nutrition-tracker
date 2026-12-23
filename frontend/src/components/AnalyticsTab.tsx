import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf, peekCache } from "../api";
import { dayMonth, dayRange, firstWeekday, monthDays, monthTitle, ru, shiftMonth, todayKey } from "../format";
import { balanceColor, calorieZone } from "../game";
import type { Dashboard, History, Month } from "../types";
import { Achievements } from "./Achievements";
import { BarChart } from "./BarChart";

const DOWS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

type Props = Shared & { active: boolean; range: 7 | 30; setRange: (range: 7 | 30) => void };

/** AnalyticsTab — вкладка аналитики: сводка за 7/30 дней, графики HP и воды, календарь месяца и ачивки. */
export function AnalyticsTab({ date, setDate, calMonth, setCalMonth, range, setRange, startAddFood, openSettings, active }: Props) {
  const [history, setHistory] = useState<History | null>(null);
  const [month, setMonth] = useState<Month | null>(null);
  const [day, setDay] = useState<Dashboard | null>(null);
  const [today, setToday] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<History>(`/api/analytics/history?days=${range}`);
    if (saved) setHistory(saved);
    api.history(range).then(setHistory, (reason) => setError(messageOf(reason, "Не удалось загрузить аналитику")));
  }, [range, active]);

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<Month>(`/api/analytics/month?month=${calMonth}`);
    if (saved) setMonth(saved);
    api.month(calMonth).then(setMonth, (reason) => setError(messageOf(reason, "Не удалось загрузить календарь")));
  }, [calMonth, active]);

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<Dashboard>(`/api/dashboard/today?date=${date}`);
    if (saved) setDay(saved);
    api.dashboard(date).then(setDay, (reason) => setError(messageOf(reason, "Не удалось загрузить день")));
  }, [date, active]);

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<Dashboard>(`/api/dashboard/today?date=${todayKey()}`);
    if (saved) setToday(saved);
    api.dashboard(todayKey()).then(setToday, () => undefined);
  }, [active]);

  const calorieLimit = history?.target ?? day?.targets.daily_calorie_target ?? 0;
  const corridorMin = history?.calorie_corridor_min ?? day?.targets.calorie_corridor_min ?? 0;
  const points = history?.points ?? [];
  const byDay = new Map((month?.days ?? []).map((item) => [item.date, item]));
  const rangeLabel = points.length ? dayRange(points[0].date, points[points.length - 1].date) : "";

  /** rangeSwitch — переключатель периода 7 или 30 дней над сводкой и графиками. */
  const rangeSwitch = (
    <div className="seg-row">
      {([7, 30] as const).map((value) => (
        <button key={value} type="button" className={`seg-btn${range === value ? " active" : ""}`} onClick={() => setRange(value)}>
          {value} дней
        </button>
      ))}
    </div>
  );

  if (history && history.logged_days === 0) {
    return (
      <section>
        <div className="section-head"><h2 className="section-title">Аналитика HP и баланс</h2></div>
        {error && <div className="detail-box error">{error}</div>}
        {rangeSwitch}
        <div className="empty-state">
          <div className="empty-ico">📜</div>
          <div className="empty-title">За {range} дней записей пока нет</div>
          <div className="empty-text">Добавьте приём пищи или загрузите JSON — здесь появятся графики HP, гидратации и баланс по дням.</div>
          <button type="button" className="btn-primary wide" onClick={startAddFood}>Добавить первый приём пищи</button>
          <button type="button" className="btn-sm wide" onClick={() => openSettings("import")}>Загрузить JSON</button>
        </div>
      </section>
    );
  }

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Аналитика HP и баланс</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      {rangeSwitch}

      <div className="stats-grid">
        <Stat label={`Среднее HP (${range} д)`} value={history ? ru(history.average_calories) : "—"} hint="по дням с записями" />
        <Stat
          label="Дней в норме"
          value={history ? `${history.norm_days} / ${range}` : "—"}
          hint={`HP в коридоре ${ru(corridorMin)}–${ru(calorieLimit)}`}
        />
        <Stat label="Погрешность дня" value={day ? `±${ru(day.calories_dev)}` : "—"} hint={`сумма ± за ${dayMonth(date)}`} />
        <Stat label="Накопленная погрешность" value={history ? `±${ru(history.cumulative_dev)}` : "—"} hint={`сумма ± за ${range} д`} />
        <Stat
          label="Накопленный дефицит"
          value={history ? `${ru(history.cumulative_deficit_kcal)} · ${ru(history.fat_equivalent_kg, 2)} кг` : "—"}
          hint="лимит минус факт · в жире"
        />
        <Stat
          label="Дней в зелёной зоне"
          value={history ? `${ru(history.green_days_percent)}%` : "—"}
          hint={`HP в коридоре ${ru(corridorMin)}–${ru(calorieLimit)}, из дней с записями`}
        />
      </div>

      <div className="chart-box">
        <div className="chart-head">
          <span className="cal-title">HP по дням</span>
          <span className="chart-range">{rangeLabel}</span>
        </div>
        <div className="chart-legend">
          <span className="legend-dash gold" /> лимит {ru(calorieLimit)} HP
        </div>
        <BarChart
          bars={points.map((point) => ({ key: point.date, value: point.calories, color: balanceColor(point.calories, calorieLimit, corridorMin) }))}
          activeKey={date}
          limit={calorieLimit}
          lineColor="rgba(217, 178, 111, 0.7)"
          height={150}
          formatValue={(value) => ru(value)}
          onSelect={setDate}
        />
      </div>

      <div className="chart-box">
        <div className="chart-head">
          <span className="cal-title">💧 Гидратация, мл</span>
          <span className="chart-range">{rangeLabel}</span>
        </div>
        <div className="chart-legend">
          <span className="legend-dash water" /> норма {ru(history?.water_target_ml ?? 0)} мл
        </div>
        <BarChart
          bars={points.map((point) => ({ key: point.date, value: point.liquid_ml, color: "var(--water)" }))}
          activeKey={date}
          limit={history?.water_target_ml ?? 0}
          lineColor="rgba(74, 163, 255, 0.75)"
          height={110}
          formatValue={(value) => ru(value)}
          onSelect={setDate}
        />
      </div>

      <div className="cal-box">
        <div className="cal-head">
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, -1))}>‹</button>
          <div className="cal-title">{monthTitle(calMonth)}</div>
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, 1))}>›</button>
        </div>
        <div className="cal-grid">
          {DOWS.map((dow) => <div key={dow} className="cal-dow">{dow}</div>)}
          {Array.from({ length: firstWeekday(calMonth) }, (_, index) => <div key={`e${index}`} className="cal-cell empty" />)}
          {monthDays(calMonth).map((key) => {
            const dayStats = byDay.get(key);
            const zone = dayStats && dayStats.calories ? calorieZone(dayStats.calories, corridorMin, calorieLimit) : "none";
            return (
              <button key={key} type="button" className={`cal-cell zone-${zone}${key === date ? " selected" : ""}`} onClick={() => setDate(key)}>
                <span>{Number(key.slice(8))}</span>
                <span className="cal-sub">{dayStats && dayStats.calories ? `${Math.round(dayStats.calories / 100) / 10}k` : "—"}</span>
              </button>
            );
          })}
        </div>
        <div className="cal-legend">
          <span><i className="zone-dot under" />недобор</span>
          <span><i className="zone-dot norm" />норма</span>
          <span><i className="zone-dot over" />перебор</span>
        </div>
      </div>

      {day && (
        <div className="day-summary">
          <div className="day-summary-head">
            <span className="cal-title">{dayMonth(day.date)}</span>
            <span className="item-meta">факт / норма</span>
          </div>
          <div className="tile-grid">
            <Tile label="HP" value={`${ru(day.eaten_calories)} / ${ru(day.targets.daily_calorie_target)}`} sub={`±${ru(day.calories_dev)}`} />
            <Tile label="Белки" value={`${ru(day.protein)} / ${day.targets.protein_target_g}`} sub="г" />
            <Tile label="Жиры" value={`${ru(day.fat)} / ${day.targets.fat_target_g}`} sub="г" />
            <Tile label="Углеводы" value={`${ru(day.carbs)} / ${day.targets.carbs_target_g}`} sub="г" />
            <Tile label="Клетчатка" value={`${ru(day.fiber)} / ${day.targets.fiber_target_g}`} sub="г" />
            <Tile label="Жидкость" value={`${ru(day.liquid_ml)} / ${ru(day.targets.daily_water_target_ml)}`} sub="мл" />
          </div>
        </div>
      )}

      <div className="section-head"><h2 className="section-title">Ачивки баланса</h2></div>
      {today && <Achievements streak={today.streak} best={today.best_streak} />}
    </section>
  );
}

/** Stat — плитка сводки аналитики: подпись, крупное значение и пояснение мелким текстом. */
function Stat({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="stat-card">
      <div className="stat-lbl">{label}</div>
      <div className="stat-val">{value}</div>
      <div className="stat-hint">{hint}</div>
    </div>
  );
}

/** Tile — ячейка итогов выбранного дня: факт к норме и единица измерения. */
function Tile({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="tile">
      <div className="tile-lbl">{label}</div>
      <div className="tile-val">
        {value} <span>{sub}</span>
      </div>
    </div>
  );
}
