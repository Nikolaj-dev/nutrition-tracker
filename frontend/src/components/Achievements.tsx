import { useEffect, useState } from "react";
import { ACHIEVEMENTS, ACHIEVEMENT_COUNT, MILESTONE_DAYS, achievement, daysLabel, heroRank, nextMilestone, unlockedCount } from "../game";

type Props = { streak: number; best: number };

export function Achievements({ streak, best }: Props) {
  const unlocked = unlockedCount(best);
  const initial = Math.min(ACHIEVEMENT_COUNT, streak + 1);
  const [selected, setSelected] = useState(initial);
  useEffect(() => setSelected(initial), [initial]);

  const next = nextMilestone(streak);
  const progress = next ? (streak - next.from) / (next.to - next.from) : 1;
  const picked = achievement(selected);
  const pickedDone = selected <= best;

  return (
    <div className="ach-panel">
      <div className="ach-hero">
        <div className="ach-hero-stats">
          <div>
            <div className="ach-big">🔥 {streak}</div>
            <div className="ach-lbl">стрик сейчас</div>
          </div>
          <div>
            <div className="ach-big">🏆 {best}</div>
            <div className="ach-lbl">рекорд</div>
          </div>
          <div>
            <div className="ach-big">{unlocked}<span>/{ACHIEVEMENT_COUNT}</span></div>
            <div className="ach-lbl">ачивок</div>
          </div>
        </div>
        <div className="ach-rank">Ранг: {heroRank(streak)}</div>
        {next ? (
          <>
            <div className="ach-next">
              <span>{achievement(next.to).emoji} {achievement(next.to).title}</span>
              <span>ещё {daysLabel(next.to - streak)}</span>
            </div>
            <div className="ach-progress">
              <div style={{ width: `${Math.round(progress * 100)}%` }} />
            </div>
          </>
        ) : (
          <div className="ach-next">🌀 Год без перерыва — все вехи пройдены</div>
        )}
        <div className="ach-rule">День засчитывается, когда HP в зелёной зоне. Пропуск или перебор обнуляет стрик, но открытые ачивки остаются.</div>
      </div>

      <div className="ach-track">
        {MILESTONE_DAYS.map((day) => {
          const item = achievement(day);
          const done = day <= best;
          return (
            <button
              key={day}
              type="button"
              className={`ach-medal${done ? " done" : ""}${day <= streak ? " live" : ""}${selected === day ? " selected" : ""}`}
              style={{ ["--tier" as string]: item.tier.color }}
              onClick={() => setSelected(day)}
            >
              <span className="ach-medal-ico">{done ? item.emoji : "🔒"}</span>
              <span className="ach-medal-day">{day} д</span>
            </button>
          );
        })}
      </div>

      <div className={`ach-detail${pickedDone ? " done" : ""}`} style={{ ["--tier" as string]: picked.tier.color }}>
        <div className="ach-detail-ico">{pickedDone || picked.major ? picked.emoji : "🔒"}</div>
        <div className="ach-detail-body">
          <div className="ach-detail-title">{picked.title}</div>
          <div className="ach-detail-desc">
            №{picked.n} · {picked.desc} · {picked.tier.name}
          </div>
          <div className="ach-detail-state">
            {pickedDone ? "✓ Получена" : `Осталось ${daysLabel(selected - streak)} без перерыва`}
          </div>
        </div>
      </div>

      <div className="ach-year" role="list" aria-label="365 ачивок">
        {ACHIEVEMENTS.map((item) => (
          <button
            key={item.n}
            type="button"
            role="listitem"
            title={item.title}
            aria-label={`${item.n}. ${item.title}`}
            className={`ach-cell${item.n <= best ? " done" : ""}${item.n <= streak ? " live" : ""}${item.major ? " major" : ""}${selected === item.n ? " selected" : ""}`}
            style={{ ["--tier" as string]: item.tier.color }}
            onClick={() => setSelected(item.n)}
          />
        ))}
      </div>
      <div className="ach-legend">
        <span><i className="ach-cell done" style={{ ["--tier" as string]: "#c27c4e" }} />получена</span>
        <span><i className="ach-cell done live" style={{ ["--tier" as string]: "#c27c4e" }} />в текущем стрике</span>
        <span><i className="ach-cell major" />веха</span>
      </div>
    </div>
  );
}
