import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf, peekCache } from "../api";
import { dayMonth, firstWeekday, monthDays, monthTitle, ru, shiftMonth, todayKey } from "../format";
import type { Weight } from "../types";
import { WeightChart } from "./WeightChart";

type Props = Shared & { active: boolean; mode: "cal" | "dyn"; setMode: (mode: "cal" | "dyn") => void };

const DOWS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const DAY_MS = 86_400_000;

/** signed — изменение веса со знаком «+» или «−» и одним знаком после запятой. */
function signed(value: number): string {
  const text = ru(Math.abs(value), 1);
  return value > 0 ? `+${text}` : value < 0 ? `−${text}` : "0";
}

/** WeightTab — вкладка «Вес»: ввод замера, сводка, график и календарь месяца. Удаление даёт 5 с на отмену. */
export function WeightTab({ calMonth, setCalMonth, toast, deferDelete, mode, setMode, active }: Props) {
  const [weights, setWeights] = useState<Weight[] | null>(null);
  const [hidden, setHidden] = useState<string | null>(null);
  const [day, setDay] = useState(todayKey);
  const [weightInput, setWeightInput] = useState("");
  const [error, setError] = useState("");

  /** load — все замеры веса с сервера (или из кэша, если нет сети). */
  async function load() {
    try {
      setWeights((await api.weights()).weights);
    } catch (reason) {
      setError(messageOf(reason, "Не удалось загрузить замеры"));
    }
  }

  useEffect(() => {
    if (!active) return;
    const saved = peekCache<{ weights: Weight[] }>("/api/weights");
    if (saved) setWeights(saved.weights);
    void load();
  }, [active]);

  /** entries — замеры без дня, который сейчас скрыт на время отмены удаления. */
  const entries = (weights ?? []).filter((item) => item.date !== hidden);
  const byDay = new Map(entries.map((item) => [item.date, item.weight_kg]));
  const selectedKg = byDay.get(day);

  /** pick — выбирает день на календаре или графике и подставляет сохранённый вес в поле. */
  function pick(key: string) {
    setDay(key);
    const kg = byDay.get(key);
    setWeightInput(kg ? String(kg) : "");
  }

  /** save — записывает вес за выбранный день; пустое или неположительное значение не отправляет. */
  async function save() {
    const parsed = Number(weightInput.replace(",", "."));
    if (!parsed || parsed <= 0) return toast("Введите вес");
    try {
      await api.putWeight(day || todayKey(), parsed);
      toast(`Вес ${ru(parsed, 1)} кг сохранён`);
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось сохранить вес"));
    }
  }

  /** remove — прячет замер выбранного дня и даёт отменить удаление. */
  function remove() {
    const target = day;
    setHidden(target);
    setWeightInput("");
    deferDelete(
      `Замер за ${dayMonth(target)} удалён`,
      async () => {
        await api.deleteWeight(target);
        await load();
        setHidden(null);
      },
      () => setHidden(null),
    );
  }

  const first = entries[0];
  const last = entries[entries.length - 1];
  const spanDays = first && last ? Math.round((Date.parse(last.date) - Date.parse(first.date)) / DAY_MS) : 0;
  const values = entries.map((item) => item.weight_kg);

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Трекинг веса</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <div className="form-row">
        <input type="date" className="form-input" value={day} onChange={(event) => pick(event.target.value)} />
        <input
          type="number"
          step="0.1"
          inputMode="decimal"
          className="form-input"
          placeholder="Вес, кг"
          value={weightInput}
          onChange={(event) => setWeightInput(event.target.value)}
        />
        <button type="button" className="btn-primary" onClick={() => void save()}>{selectedKg ? "Обновить" : "Записать"}</button>
      </div>
      {selectedKg !== undefined && (
        <div className="selected-row">
          <span>
            {dayMonth(day)} · <b>{ru(selectedKg, 1)} кг</b>
          </span>
          <button type="button" className="link-danger" onClick={remove}>Удалить замер</button>
        </div>
      )}

      {entries.length > 0 && (
        <div className="stats-grid three">
          <div className="stat-card">
            <div className="stat-lbl">Сейчас</div>
            <div className="stat-val">{ru(last.weight_kg, 1)} кг</div>
            <div className="stat-hint">{dayMonth(last.date)}</div>
          </div>
          <div className="stat-card">
            <div className="stat-lbl">Изменение</div>
            <div className={`stat-val ${last.weight_kg < first.weight_kg ? "good" : last.weight_kg > first.weight_kg ? "bad" : ""}`}>
              {signed(last.weight_kg - first.weight_kg)} кг
            </div>
            <div className="stat-hint">за {spanDays} дн</div>
          </div>
          <div className="stat-card">
            <div className="stat-lbl">Мин / макс</div>
            <div className="stat-val">{ru(Math.min(...values), 1)}–{ru(Math.max(...values), 1)}</div>
            <div className="stat-hint">кг за период</div>
          </div>
        </div>
      )}

      <div className="seg-row">
        <button type="button" className={`seg-btn${mode === "cal" ? " active" : ""}`} onClick={() => setMode("cal")}>По календарю</button>
        <button type="button" className={`seg-btn${mode === "dyn" ? " active" : ""}`} onClick={() => setMode("dyn")}>Только замеры</button>
      </div>
      <div className="chart-box">
        {weights === null ? (
          <div className="item-meta">Загрузка…</div>
        ) : entries.length === 0 ? (
          <div className="item-meta">Замеров веса пока нет — введите первый выше.</div>
        ) : (
          <>
            <div className="chart-legend">
              <span className="legend-line gold" /> вес
              {entries.length >= 3 && (
                <>
                  <span className="legend-dash muted" /> среднее за 7 дней
                </>
              )}
            </div>
            <WeightChart entries={entries} mode={mode} selected={day} onSelect={pick} />
          </>
        )}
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
            const kg = byDay.get(key);
            return (
              <button key={key} type="button" className={`cal-cell${key === day ? " selected" : ""}`} onClick={() => pick(key)}>
                <span>{Number(key.slice(8))}</span>
                <span className="cal-sub">{kg ? ru(kg, 1) : ""}</span>
                {kg !== undefined && <i className="cal-dot" />}
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
