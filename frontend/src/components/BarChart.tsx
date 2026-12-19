import { dayMonth } from "../format";

export type Bar = { key: string; value: number; color: string };

type Props = {
  bars: Bar[];
  activeKey: string;
  limit: number;
  lineColor: string;
  height: number;
  formatValue: (value: number) => string;
  onSelect: (key: string) => void;
};

const HEADROOM = 1.15;

function tickIndexes(count: number): number[] {
  if (count <= 10) return Array.from({ length: count }, (_, index) => index);
  const step = 5;
  const ticks: number[] = [];
  for (let index = count - 1; index >= 0; index -= step) ticks.unshift(index);
  return ticks;
}

export function BarChart({ bars, activeKey, limit, lineColor, height, formatValue, onSelect }: Props) {
  const maxValue = Math.max(0, ...bars.map((bar) => bar.value));
  const yMax = Math.max(limit * HEADROOM, maxValue * HEADROOM, 1);
  const pct = (value: number) => `${(value / yMax) * 100}%`;
  const dense = bars.length > 10;
  const ticks = tickIndexes(bars.length);

  return (
    <div className={`bc${dense ? " dense" : ""}`}>
      <div className="bc-plot" style={{ height }}>
        {limit > 0 && <div className="bc-line" style={{ bottom: pct(limit), borderTopColor: lineColor }} />}
        <div className="bc-cols">
          {bars.map((bar) => {
            const active = bar.key === activeKey;
            const showValue = bar.value > 0 && (!dense || active);
            return (
              <button
                key={bar.key}
                type="button"
                className={`bc-col${active ? " active" : ""}`}
                aria-label={`${dayMonth(bar.key)}: ${formatValue(bar.value)}`}
                onClick={() => onSelect(bar.key)}
              >
                <div className="bc-bar" style={{ height: pct(bar.value), backgroundColor: bar.color, color: bar.color }}>
                  {showValue && <span className="bc-val">{formatValue(bar.value)}</span>}
                </div>
              </button>
            );
          })}
        </div>
      </div>
      <div className="bc-axis">
        {ticks.map((index, order) => {
          const key = bars[index].key;
          const day = Number(key.slice(8, 10));
          const withMonth = order === 0 || bars[ticks[order - 1]].key.slice(5, 7) !== key.slice(5, 7);
          return (
            <span
              key={key}
              className={`bc-tick${key === activeKey ? " active" : ""}`}
              style={{ left: `${((index + 0.5) / bars.length) * 100}%` }}
            >
              {withMonth ? dayMonth(key) : day}
            </span>
          );
        })}
      </div>
    </div>
  );
}
