import { motion } from "motion/react";
import { Tooltip } from "../ui";
import { todayISO } from "../../lib/hooks";
export default function Heatmap({
  data = [],
  weeks = 52,
}: {
  data?: { date: string; count: number; seconds: number }[];
  weeks?: number;
}) {
  const map = new Map(data.map((d) => [d.date, d]));
  const end = new Date(todayISO() + "T12:00:00");
  const start = new Date(end);
  start.setDate(start.getDate() - weeks * 7 + 1);
  start.setDate(start.getDate() - start.getDay());
  const days = Array.from({ length: weeks * 7 }, (_, i) => {
    const d = new Date(start);
    d.setDate(start.getDate() + i);
    const iso = d.toLocaleDateString("sv-SE");
    return { date: iso, ...map.get(iso) };
  });
  return (
    <div className="heatmap-wrap">
      <div className="heatmap-labels">
        <span>一</span>
        <span>三</span>
        <span>五</span>
      </div>
      <div
        className="heatmap-grid"
        style={{ gridTemplateColumns: `repeat(${weeks}, minmax(6px,1fr))` }}
      >
        {days.map((d, i) => {
          const count = d.count || 0;
          const level =
            count === 0
              ? 0
              : count < 3
                ? 1
                : count < 6
                  ? 2
                  : count < 10
                    ? 3
                    : 4;
          return (
            <Tooltip
              key={d.date}
              label={`${d.date} · ${count} 次学习事件 · ${Math.round((d.seconds || 0) / 60)} 分钟`}
            >
              <motion.button
                type="button"
                aria-label={`${d.date} ${count} 次学习事件`}
                className={`heat-cell heat-${level}`}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: Math.min(i * 0.0015, 0.4) }}
              />
            </Tooltip>
          );
        })}
      </div>
      <div className="heatmap-legend">
        <span>少</span>
        {[0, 1, 2, 3, 4].map((l) => (
          <i key={l} className={`heat-cell heat-${l}`} />
        ))}
        <span>多</span>
      </div>
    </div>
  );
}
