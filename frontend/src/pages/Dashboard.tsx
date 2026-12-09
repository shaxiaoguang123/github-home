import { useState, useCallback } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, patch, refresh, post } from "../lib/api";
import { errorToast } from "../lib/store";
import { AnimatedNumber } from "../components/motion";
import {
  Button,
  PageHead,
  PanelHeader,
  PanelBody,
  Loading,
  ErrorState,
} from "../components/ui";
type Day = { notes: number; reviews: number; tasks: number; seconds: number };
type Item = { id: number; title: string };
type Overview = {
  today: string;
  start: string;
  end: string;
  days: Record<string, Day>;
  notes: number;
  questions: number;
  reviews: number;
  seconds: number;
  tasks: Item[];
  note: Item | null;
  practice: number | null;
  pending: number;
};
const filters = {
  all: "全部活动",
  notes: "笔记",
  reviews: "刷题",
  tasks: "任务",
  seconds: "专注",
};
function describe(d: Day) {
  return `笔记 ${d.notes} 篇 · 刷题 ${d.reviews} 次 · 完成 ${d.tasks} 项 · 专注 ${Math.floor(d.seconds / 60)} 分钟`;
}
export default function Dashboard() {
  const scrollLatest = useCallback((el: HTMLDivElement | null) => {
    if (el) el.scrollLeft = el.scrollWidth;
  }, []);
  const [year, setYear] = useState(""),
    [filter, setFilter] = useState<keyof typeof filters>("all"),
    [selected, select] = useState("");
  const q = useQuery({
    queryKey: ["overview", year],
    queryFn: () =>
      api<Overview>("/v3/overview" + (year ? "?year=" + year : "")),
    refetchOnMount: "always",
  });
  const events = useQuery({
    queryKey: ["overview", "day", selected],
    queryFn: () =>
      api<{
        notes: Item[];
        tasks: Item[];
        reviews: (Item & { rating: number })[];
      }>("/v3/activity?day=" + selected),
    enabled: !!selected,
  });
  if (q.isError)
    return <ErrorState error={q.error} retry={() => void q.refetch()} />;
  if (!q.data) return <Loading />;
  const d = q.data,
    zero = { notes: 0, reviews: 0, tasks: 0, seconds: 0 },
    first = Date.parse(d.start),
    offset = (new Date(first).getUTCDay() + 6) % 7;
  const dates = Array.from(
    { length: 1 + (Date.parse(d.end) - first) / 86400000 },
    (_, i) => new Date(first + i * 86400000).toISOString().slice(0, 10),
  );
  const active =
    selected || [...dates].reverse().find((x) => x <= d.today) || d.start;
  return (
    <>
      <PageHead
        eyebrow={d.today}
        title="学习总览"
        actions={
          <>
            <Button asChild>
              <Link to="/workspace/new/note">写笔记</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link to="/workspace/import">导入题目</Link>
            </Button>
          </>
        }
      />
      <div className="v3-numbers">
        {[
          ["笔记总数", d.notes, "notebooks"],
          ["题库总数", d.questions, "content/question"],
          ["今日刷题", d.reviews, "practice"],
          ["本周专注", Math.floor(d.seconds / 60) + " 分钟", "study"],
        ].map(([title, n, url]) => (
          <Link key={title} to={"/workspace/" + url}>
            {title}
            <strong>
              {typeof n === "number" ? <AnimatedNumber value={n} /> : n}
            </strong>
          </Link>
        ))}
      </div>
      <section className="panel dashboard-activity">
        <PanelHeader
          title="学习活动"
          actions={
            <>
              <select
                aria-label="活动年份"
                value={year}
                onChange={(e) => {
                  setYear(e.target.value);
                  select("");
                }}
              >
                <option value="">过去一年</option>
                {Array.from(
                  { length: Number(d.today.slice(0, 4)) - 1899 },
                  (_, i) => (
                    <option key={i}>{Number(d.today.slice(0, 4)) - i}</option>
                  ),
                )}
              </select>
              <select
                aria-label="活动类型"
                value={filter}
                onChange={(e) =>
                  setFilter(e.target.value as keyof typeof filters)
                }
              >
                {Object.entries(filters).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </>
          }
        />
        <PanelBody>
          <div key={year} ref={scrollLatest} style={{ overflowX: "auto" }}>
            <div className="v3-year">
              {dates.map((date, i) => {
                const a = d.days[date] || zero,
                  n =
                    filter === "all"
                      ? a.notes + a.reviews + a.tasks + Number(a.seconds > 0)
                      : filter === "seconds"
                        ? Math.ceil(a.seconds / 600)
                        : a[filter];
                const col = Math.floor((i + offset) / 7) + 1;
                return (
                  <div key={date} style={{ display: "contents" }}>
                    {date.endsWith("-01") && (
                      <small style={{ gridColumn: col, gridRow: 1 }}>
                        {Number(date.slice(5, 7))}月
                      </small>
                    )}
                    <button
                      type="button"
                      style={{
                        gridColumn: col,
                        gridRow: 2 + ((i + offset) % 7),
                      }}
                      disabled={date > d.today}
                      title={date + " " + describe(a)}
                      aria-label={date + " " + describe(a)}
                      aria-pressed={active === date}
                      onClick={() => select(date)}
                      className={
                        "heat-cell heat-" +
                        (n === 0 ? 0 : n < 3 ? 1 : n < 6 ? 2 : n < 10 ? 3 : 4)
                      }
                    />
                  </div>
                );
              })}
            </div>
          </div>
          <p aria-live="polite">
            {active} · {describe(d.days[active] || zero)}
          </p>
          {selected && (
            <div className="v3-day">
              {events.isLoading ? (
                <Loading />
              ) : events.isError ? (
                <ErrorState error={events.error} />
              ) : (
                <>
                  {["all", "notes"].includes(filter) &&
                    events.data?.notes.map((n) => (
                      <Link key={n.id} to={"/workspace/editor/" + n.id}>
                        笔记 · {n.title}
                      </Link>
                    ))}
                  {["all", "reviews"].includes(filter) &&
                    events.data?.reviews.map((r, i) => (
                      <span key={i}>
                        刷题 ·{" "}
                        {r.id ? (
                          <Link to={"/workspace/editor/" + r.id}>
                            {r.title}
                          </Link>
                        ) : (
                          "已移除"
                        )}{" "}
                        · {["", "忘记", "困难", "基本掌握", "熟练"][r.rating]}
                      </span>
                    ))}
                  {["all", "tasks"].includes(filter) &&
                    events.data?.tasks.map((t) => (
                      <Link key={t.id} to={"/workspace/tasks?task=" + t.id}>
                        已完成 · {t.title}
                      </Link>
                    ))}
                </>
              )}
            </div>
          )}
          <small>
            同一篇笔记每天计一次。全部活动中，有专注记录的日期加一次。
          </small>
        </PanelBody>
      </section>
      <div className="v3-columns">
        <section className="panel">
          <PanelHeader title={<Link to="/workspace/tasks">今日任务 →</Link>} />
          <PanelBody className="dashboard-task-list">
            {!d.tasks.length && <p>今天没有到期任务</p>}
            {d.tasks.map((t) => (
              <label key={t.id}>
                <input
                  type="checkbox"
                  checked={false}
                  onChange={async () => {
                    try {
                      await patch("/tasks/" + t.id, { status: "done" });
                      await refresh();
                      await q.refetch();
                    } catch (e) {
                      errorToast(e);
                    }
                  }}
                />{" "}
                {t.title}
              </label>
            ))}
          </PanelBody>
        </section>
        <section className="panel" aria-label="继续学习">
          <PanelHeader title="继续学习" />
          <PanelBody className="dashboard-continue">
            <Link
              to={
                d.practice
                  ? "/workspace/practice?session=" + d.practice
                  : "/workspace/practice"
              }
            >
              {d.practice ? "继续上次练习" : "开始练习"} →
            </Link>
            <Link to="/workspace/reviews">今日复习 →</Link>
            {d.note && (
              <Link to={"/workspace/editor/" + d.note.id}>
                最近编辑 · {d.note.title}
              </Link>
            )}
            <Link to="/workspace/import">待校对资料 · {d.pending}</Link>
          </PanelBody>
        </section>
      </div>
      <section className="panel dashboard-recent">
        <PanelHeader title="最近动态" />
        <PanelBody>
          {Object.keys(d.days)
            .sort()
            .reverse()
            .slice(0, 7)
            .map((date) => (
              <p key={date}>
                {date} · {describe(d.days[date])}
              </p>
            ))}
          {!Object.keys(d.days).length && <p>这个时间段暂无学习记录。</p>}
        </PanelBody>
      </section>
      {!d.notes && !d.questions && (
        <Button
          variant="secondary"
          onClick={async () => {
            if (!confirm("添加演示资料？")) return;
            try {
              await post("/admin/seed-demo");
              await refresh();
              await q.refetch();
            } catch (e) {
              errorToast(e);
            }
          }}
        >
          添加演示资料
        </Button>
      )}
    </>
  );
}
