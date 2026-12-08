import { motion } from "motion/react";
import { Tooltip } from "../ui";
import { todayISO } from "../../lib/hooks";
export default function Heatmap({
  data = [],
  weeks = 53,
  rangeDays,
}: {
  data?: { date: string; count: number; seconds: number }[];
  weeks?: number;
  rangeDays?: number;
}) {
  const map = new Map(data.map((d) => [d.date, d]));
  const today = todayISO();
  const end = new Date(today + "T12:00:00Z");
  end.setUTCDate(end.getUTCDate() + (6 - end.getUTCDay()));
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - weeks * 7 + 1);
  const earliest = new Date(today + "T12:00:00Z");
  earliest.setUTCDate(earliest.getUTCDate() - (rangeDays || weeks * 7) + 1);
  const rangeStart = earliest.toISOString().slice(0, 10);
  const days = Array.from({ length: weeks * 7 }, (_, i) => {
    const day = new Date(start);
    day.setUTCDate(start.getUTCDate() + i);
    const iso = day.toISOString().slice(0, 10);
    return {
      date: iso,
      ...map.get(iso),
      hidden: iso > today || iso < rangeStart,
    };
  });
  return (
    <div
      className={weeks < 20 ? "heatmap-wrap heatmap-compact" : "heatmap-wrap"}
    >
      <div className="heatmap-labels">
        <span>一</span>
        <span>三</span>
        <span>五</span>
      </div>
      <div
        className="heatmap-grid"
        style={{
          gridTemplateColumns: `repeat(${weeks}, minmax(6px,1fr))`,
          minWidth: Math.min(700, weeks * (weeks < 20 ? 25 : 13)),
          maxWidth: weeks < 20 ? Math.min(480, weeks * 38) : undefined,
        }}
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
                className={`heat-cell heat-${level} ${d.hidden ? "heat-future" : ""}`}
                disabled={d.hidden}
                aria-hidden={d.hidden || undefined}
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
