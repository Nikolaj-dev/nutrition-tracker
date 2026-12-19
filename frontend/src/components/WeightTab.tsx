import { useEffect, useState } from "react";
import type { Shared } from "../App";
import { api, messageOf } from "../api";
import { monthDays, shiftMonth, todayKey } from "../format";
import type { Weight } from "../types";

type Props = Shared & { mode: "cal" | "dyn"; setMode: (mode: "cal" | "dyn") => void };

const DAY_MS = 86_400_000;

function chartX(entries: Weight[], index: number, mode: "cal" | "dyn"): number {
  if (entries.length === 1) return 160;
  if (mode === "dyn") return 24 + (index / (entries.length - 1)) * 272;
  const first = Date.parse(entries[0].date);
  const span = Math.max(DAY_MS, Date.parse(entries[entries.length - 1].date) - first);
  return 24 + ((Date.parse(entries[index].date) - first) / span) * 272;
}

export function WeightTab({ calMonth, setCalMonth, toast, mode, setMode }: Props) {
  const [weights, setWeights] = useState<Weight[] | null>(null);
  const [day, setDay] = useState(todayKey);
  const [value, setValue] = useState("");
  const [error, setError] = useState("");

  async function load() {
    try {
      setWeights((await api.weights()).weights);
    } catch (reason) {
      setError(messageOf(reason, "Не удалось загрузить замеры"));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const byDay = new Map((weights ?? []).map((item) => [item.date, item.weight_kg]));

  async function save() {
    const parsed = Number(value.replace(",", "."));
    if (!parsed || parsed <= 0) return toast("Введите вес");
    try {
      await api.putWeight(day || todayKey(), parsed);
      toast(`Вес ${parsed} кг сохранён`);
      setValue("");
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось сохранить вес"));
    }
  }

  async function remove() {
    try {
      await api.deleteWeight(day);
      toast("Замер удалён");
      setValue("");
      await load();
    } catch (reason) {
      toast(messageOf(reason, "Не удалось удалить замер"));
    }
  }

  const entries = weights ?? [];
  const values = entries.map((item) => item.weight_kg);
  const min = Math.min(...values) - 0.5;
  const max = Math.max(...values) + 0.5;
  const chartY = (kg: number) => 110 - ((kg - min) / Math.max(0.1, max - min)) * 84;
  const points = entries.map((item, index) => `${chartX(entries, index, mode)},${chartY(item.weight_kg)}`).join(" ");

  return (
    <section>
      <div className="section-head"><h2 className="section-title">Трекинг веса</h2></div>
      {error && <div className="detail-box error">{error}</div>}
      <div className="form-row">
        <input type="date" className="form-input" value={day} onChange={(event) => setDay(event.target.value)} />
        <input
          type="number"
          step="0.1"
          className="form-input"
          placeholder="кг (напр. 94.5)"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <button type="button" className="btn-sm" onClick={() => void save()}>Записать</button>
        {byDay.has(day) && <button type="button" className="btn-sm danger" aria-label="Удалить замер" onClick={() => void remove()}>✕</button>}
      </div>
      <div className="seg-row">
        <button type="button" className={`seg-btn${mode === "cal" ? " active" : ""}`} onClick={() => setMode("cal")}>Календарный</button>
        <button type="button" className={`seg-btn${mode === "dyn" ? " active" : ""}`} onClick={() => setMode("dyn")}>Динамика</button>
      </div>
      <div className="chart-box">
        {weights === null ? (
          <div className="item-meta">Загрузка…</div>
        ) : entries.length === 0 ? (
          <div className="item-meta">Замеров веса пока нет</div>
        ) : (
          <>
            <div className="item-meta" style={{ marginBottom: 6 }}>
              Режим: {mode === "dyn" ? "Динамика (без пустых дней)" : "Календарный"}
            </div>
            <svg viewBox="0 0 320 130" style={{ width: "100%", height: 130 }}>
              <polyline fill="none" stroke="var(--gold)" strokeWidth="2.5" points={points} />
              {entries.map((item, index) => {
                const x = chartX(entries, index, mode);
                const y = chartY(item.weight_kg);
                return (
                  <g key={item.date}>
                    <circle cx={x} cy={y} r="4" fill="#7be06c" />
                    <text x={x} y={y - 8} fill="#ece6db" fontSize="8" textAnchor="middle">{item.weight_kg}</text>
                    <text x={x} y="124" fill="#9b958a" fontSize="8" textAnchor="middle">{item.date.slice(5)}</text>
                  </g>
                );
              })}
            </svg>
          </>
        )}
      </div>
      <div className="cal-box">
        <div className="cal-head">
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, -1))}>‹</button>
          <div className="cal-title">Календарь замеров · {calMonth}</div>
          <button type="button" className="date-btn" onClick={() => setCalMonth(shiftMonth(calMonth, 1))}>›</button>
        </div>
        <div className="cal-grid">
          {monthDays(calMonth).map((key) => {
            const kg = byDay.get(key);
            return (
              <div
                key={key}
                className={`cal-cell${kg ? " selected" : ""}`}
                onClick={() => {
                  setDay(key);
                  setValue(kg ? String(kg) : "");
                }}
              >
                <span>{Number(key.slice(8))}</span>
                <span className="cal-sub">{kg ? `${kg}кг` : ""}</span>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
