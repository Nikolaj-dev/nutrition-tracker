import { motion, useReducedMotion } from "framer-motion";
import { formatNumber, zoneColor, zoneLabel } from "../format";
import type { Zone } from "../types";

export function DeficitRing({
  eaten,
  target,
  remaining,
  zone,
}: {
  eaten: number;
  target: number;
  remaining: number;
  zone: Zone;
}) {
  const reduce = useReducedMotion();
  const radius = 86;
  const circumference = 2 * Math.PI * radius;
  const progress = target > 0 ? Math.max(0, Math.min(eaten / target, 1)) : 0;
  const color = zoneColor(zone);
  const over = remaining < 0;

  return (
    <div className="relative mx-auto h-56 w-56">
      <svg viewBox="0 0 220 220" className="h-full w-full">
        <circle cx="110" cy="110" r={radius} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="14" />
        <g transform="rotate(-90 110 110)">
          <motion.circle
            cx="110"
            cy="110"
            r={radius}
            fill="none"
            stroke={color}
            strokeWidth="14"
            strokeLinecap="round"
            strokeDasharray={circumference}
            initial={{ strokeDashoffset: circumference }}
            animate={{ strokeDashoffset: circumference * (1 - progress) }}
            transition={{ duration: reduce ? 0 : 0.8, ease: "easeOut" }}
          />
        </g>
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <div className="text-4xl font-extrabold tracking-tight" style={{ color }}>
          {formatNumber(Math.abs(remaining), 0)}
        </div>
        <div className="mt-1 text-sm text-slate-300">{over ? "ккал сверх лимита" : "ккал осталось"}</div>
        <div className="mt-1 text-xs uppercase tracking-wide text-slate-500">{zoneLabel(zone)}</div>
      </div>
    </div>
  );
}
