import { ru } from "../format";
import type { Weight } from "../types";

const W = 320;
const H = 190;
const PAD = { left: 34, right: 14, top: 18, bottom: 24 };
const DAY_MS = 86_400_000;
const AVG_WINDOW_DAYS = 7;
const MIN_TICK_GAP = 48;
const STEPS = [0.2, 0.5, 1, 2, 5, 10];

type Props = { entries: Weight[]; mode: "cal" | "dyn"; selected: string; onSelect: (day: string) => void };

/** niceTicks — ровные деления оси Y. Подбирает шаг из STEPS так, чтобы на графике было около пяти линий. */
function niceTicks(min: number, max: number): number[] {
  const step = STEPS.find((candidate) => (max - min) / candidate <= 5) ?? 10;
  const ticks: number[] = [];
  for (let value = Math.ceil(min / step) * step; value <= max + 1e-9; value += step) ticks.push(Number(value.toFixed(2)));
  return ticks;
}

/** movingAverage — среднее веса за 7 дней, заканчивающихся датой каждой точки. Нужно для пунктира на графике. */
function movingAverage(entries: Weight[]): number[] {
  return entries.map((entry) => {
    const windowEnd = Date.parse(entry.date);
    const recent = entries.filter((other) => {
      const time = Date.parse(other.date);
      return time <= windowEnd && time > windowEnd - AVG_WINDOW_DAYS * DAY_MS;
    });
    return recent.reduce((sum, other) => sum + other.weight_kg, 0) / recent.length;
  });
}

/** shortDate — дата на оси X в виде «17.12». */
function shortDate(key: string): string {
  return `${key.slice(8, 10)}.${key.slice(5, 7)}`;
}

/** WeightChart — линия веса на вкладке «Вес»: по календарю или только по замерам, с подписями крайних точек и средним за неделю. */
export function WeightChart({ entries, mode, selected, onSelect }: Props) {
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const values = entries.map((entry) => entry.weight_kg);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const margin = Math.max(0.3, (high - low) * 0.15);
  const yMin = low - margin;
  const yMax = high + margin;
  const first = Date.parse(entries[0].date);
  const spanMs = Math.max(DAY_MS, Date.parse(entries[entries.length - 1].date) - first);

  /** x — горизонталь точки: в режиме dyn равномерно по замерам, иначе по календарным дням. */
  const x = (index: number) => {
    if (entries.length === 1) return PAD.left + plotW / 2;
    if (mode === "dyn") return PAD.left + (index / (entries.length - 1)) * plotW;
    return PAD.left + ((Date.parse(entries[index].date) - first) / spanMs) * plotW;
  };
  /** y — вертикаль веса на шкале от yMin до yMax. */
  const y = (kg: number) => PAD.top + (1 - (kg - yMin) / (yMax - yMin)) * plotH;

  const line = entries.map((entry, index) => `${x(index)},${y(entry.weight_kg)}`).join(" ");
  const average = entries.length >= 3 ? movingAverage(entries) : [];
  const averageLine = average.map((kg, index) => `${x(index)},${y(kg)}`).join(" ");

  const lowIndex = values.indexOf(low);
  const highIndex = values.indexOf(high);
  const selectedIndex = entries.findIndex((entry) => entry.date === selected);
  const labelOrder = [selectedIndex, entries.length - 1, 0, lowIndex, highIndex].filter((index, position, all) => index >= 0 && all.indexOf(index) === position);
  const placed: { x: number; y: number }[] = [];
  const labels = labelOrder.flatMap((index) => {
    const px = x(index);
    const above = y(entries[index].weight_kg) - 9;
    const py = above < PAD.top + 4 ? y(entries[index].weight_kg) + 16 : above;
    if (placed.some((other) => Math.abs(other.x - px) < 30 && Math.abs(other.y - py) < 12)) return [];
    placed.push({ x: px, y: py });
    const anchor: "start" | "end" | "middle" = px < PAD.left + 14 ? "start" : px > W - PAD.right - 14 ? "end" : "middle";
    return [{ index, px, py, anchor }];
  });

  const tickCandidates = [entries.length - 1, ...Array.from({ length: entries.length - 1 }, (_, index) => index)];
  const xTicks: number[] = [];
  for (const index of tickCandidates) {
    if (xTicks.every((other) => Math.abs(x(other) - x(index)) >= MIN_TICK_GAP)) xTicks.push(index);
    if (xTicks.length >= 5) break;
  }

  return (
    <svg className="weight-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="График веса">
      {niceTicks(yMin, yMax).map((tick) => (
        <g key={tick}>
          <line x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} className="grid-line" />
          <text x={PAD.left - 6} y={y(tick) + 3} className="axis-text" textAnchor="end">{ru(tick, 1)}</text>
        </g>
      ))}
      <line x1={PAD.left} x2={W - PAD.right} y1={H - PAD.bottom} y2={H - PAD.bottom} className="axis-line" />
      {xTicks.map((index) => (
        <text key={entries[index].date} x={x(index)} y={H - 8} className="axis-text" textAnchor="middle">
          {shortDate(entries[index].date)}
        </text>
      ))}
      {averageLine && <polyline points={averageLine} className="avg-line" />}
      <polyline points={line} className="weight-line" />
      {entries.map((entry, index) => (
        <g key={entry.date} className="weight-point" onClick={() => onSelect(entry.date)}>
          <circle cx={x(index)} cy={y(entry.weight_kg)} r="11" fill="transparent" />
          <circle
            cx={x(index)}
            cy={y(entry.weight_kg)}
            r={entry.date === selected ? 5 : 3.2}
            className={entry.date === selected ? "dot active" : "dot"}
          />
        </g>
      ))}
      {labels.map(({ index, px, py, anchor }) => (
        <text key={`l${index}`} x={px} y={py} className={`point-label${index === selectedIndex ? " active" : ""}`} textAnchor={anchor}>
          {ru(entries[index].weight_kg, 1)}
        </text>
      ))}
    </svg>
  );
}
