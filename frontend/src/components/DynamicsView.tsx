import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useData } from "../dev/DevMode";
import { formatNumber } from "../format";
import type { History } from "../types";

export function DynamicsView() {
  const [days, setDays] = useState<7 | 30>(7);
  const [data, setData] = useState<History | null>(null);
  const [error, setError] = useState("");
  const api = useData();

  useEffect(() => {
    let active = true;
    setError("");
    api.getHistory(days)
      .then((history) => {
        if (active) setData(history);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить график");
      });
    return () => {
      active = false;
    };
  }, [api, days]);

  const deficit = data?.cumulative_deficit_kcal ?? 0;
  const surplus = deficit < 0;

  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-extrabold">Динамика</h1>
        <div className="grid grid-cols-2 rounded-2xl border border-white/10 bg-slate-900/80 p-1">
          {([7, 30] as const).map((option) => (
            <button key={option} type="button" onClick={() => setDays(option)} className={`min-h-10 rounded-xl px-3 text-sm ${days === option ? "bg-white/10 font-semibold" : "text-slate-400"}`}>
              {option} дней
            </button>
          ))}
        </div>
      </div>
      {error && <p className="rounded-2xl border border-over/40 bg-over/10 px-3 py-2 text-sm">{error}</p>}
      <article className="rounded-3xl border border-white/10 bg-slate-900/80 p-3 backdrop-blur-md">
        <h2 className="px-1 text-sm text-slate-300">Калории по дням</h2>
        <p className="px-1 pb-2 text-xs text-slate-500">Пунктир — лимит {data ? formatNumber(data.target, 0) : "2100"} ккал</p>
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data?.points ?? []}>
              <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
              <XAxis dataKey="date" tickFormatter={(value) => String(value).slice(8)} stroke="#94a3b8" fontSize={11} interval={days === 30 ? 4 : 0} />
              <YAxis stroke="#94a3b8" fontSize={11} width={36} />
              <Tooltip
                cursor={{ fill: "rgba(255,255,255,0.04)" }}
                contentStyle={{ background: "#111827", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 12 }}
                labelFormatter={(label) => String(label)}
              />
              {data && <ReferenceLine y={data.target} stroke="#94a3b8" strokeDasharray="4 4" />}
              <Bar dataKey="calories" radius={[6, 6, 0, 0]}>
                {(data?.points ?? []).map((point) => (
                  <Cell key={point.date} fill={point.in_deficit ? "#10B981" : "#EF4444"} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </article>

      <div className="grid grid-cols-2 gap-2">
        <Stat label="Среднее за дни с записями" value={`${formatNumber(data?.average_calories ?? 0, 0)} ккал`} />
        <Stat label={surplus ? "Профицит за период" : "Накопленный дефицит"} value={`${formatNumber(Math.abs(deficit), 0)} ккал`} />
        <Stat label={surplus ? "Эквивалент набора" : "Эквивалент жира"} value={`${formatNumber(Math.abs(data?.fat_equivalent_kg ?? 0), 3)} кг`} />
        <Stat label="Дни в зелёной зоне" value={`${formatNumber(data?.green_days_percent ?? 0, 0)}%`} hint={`Учтено дней: ${data?.logged_days ?? 0}`} />
      </div>

      <article className="rounded-3xl border border-white/10 bg-slate-900/80 p-3 backdrop-blur-md">
        <h2 className="px-1 pb-2 text-sm text-slate-300">Гидратация, мл</h2>
        <div className="h-48">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data?.points ?? []}>
              <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
              <XAxis dataKey="date" tickFormatter={(value) => String(value).slice(8)} stroke="#94a3b8" fontSize={11} interval={days === 30 ? 4 : 0} />
              <YAxis stroke="#94a3b8" fontSize={11} width={36} />
              <Tooltip contentStyle={{ background: "#111827", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 12 }} />
              {data && <ReferenceLine y={data.water_target_ml} stroke="#38BDF8" strokeDasharray="4 4" />}
              <Bar dataKey="liquid_ml" fill="#38BDF8" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </article>
    </section>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-slate-900/80 p-3">
      <div className="text-xs text-slate-400">{label}</div>
      <div className="mt-1 text-lg font-bold">{value}</div>
      {hint && <div className="text-xs text-slate-500">{hint}</div>}
    </div>
  );
}
