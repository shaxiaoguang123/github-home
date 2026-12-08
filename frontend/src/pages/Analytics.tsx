import { useState, useEffect, useMemo, Suspense, lazy, useRef } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Play,
  Pause,
  Square,
  Clock,
  Download,
  Edit3,
  Save,
  Target,
  BookOpen,
} from "lucide-react";
import { api, post, patch, put, download, refresh, params } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { dateLabel, formatTime, todayISO, useDebounce } from "../lib/hooks";
import {
  Button,
  IconButton,
  PageHead,
  Field,
  Modal,
  Empty,
  Loading,
  ErrorState,
  Tabs,
  tabPanel,
} from "../components/ui";
import { MarkdownEditor } from "../components/markdown/Editor";
import Heatmap from "../components/charts/Heatmap";
const Chart = lazy(() => import("../components/charts/Chart"));
export function AnalyticsPage() {
  const [days, setDays] = useState(30),
    [category, setCategory] = useState(""),
    [period, setPeriod] = useState("day");
  const q = useQuery({
    queryKey: ["analytics", days, category],
    queryFn: () => api(`/analytics?${params({ days, category_id: category })}`),
  });
  const cats = useQuery({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const trend = useMemo(() => {
    const source = q.data?.trend || [];
    if (period === "day") return source;
    const map: Record<string, any> = {};
    for (const d of source) {
      const date = new Date(d.date + "T00:00:00");
      if (period === "week")
        date.setDate(date.getDate() - ((date.getDay() + 6) % 7));
      const key =
        period === "month"
          ? d.date.slice(0, 7)
          : date.toLocaleDateString("sv-SE");
      map[key] ??= {
        date: key,
        seconds: 0,
        reviews: 0,
        questions: 0,
        wrong: 0,
      };
      for (const k of ["seconds", "reviews", "questions", "wrong"])
        map[key][k] += d[k] || 0;
    }
    return Object.values(map);
  }, [q.data, period]);
  if (q.isLoading) return <Loading />;
  if (q.isError) return <ErrorState error={q.error} />;
  const d = q.data,
    s = d.summary;
  const grid = {
    left: 42,
    right: 20,
    top: 25,
    bottom: 35,
    containLabel: false,
  };
  const line = {
    tooltip: { trigger: "axis" },
    grid,
    xAxis: {
      type: "category",
      data: trend.map((x: any) => x.date.slice(5)),
      axisLine: { lineStyle: { color: "#b5bcae" } },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      name: "分钟",
      splitLine: { lineStyle: { color: "#dce2d933" } },
    },
    series: [
      {
        type: "line",
        name: "学习分钟",
        data: trend.map((x: any) => Math.round((x.seconds || 0) / 60)),
        smooth: 0.25,
        symbol: "circle",
        symbolSize: 5,
        lineStyle: { width: 2 },
        areaStyle: { opacity: 0.09 },
      },
    ],
  };
  const reviews = {
    tooltip: { trigger: "axis" },
    legend: { bottom: 0 },
    grid: { ...grid, bottom: 55 },
    xAxis: {
      type: "category",
      data: trend.map((x: any) => x.date.slice(5)),
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      splitLine: { lineStyle: { color: "#dce2d933" } },
    },
    series: [
      {
        name: "复习次数",
        type: "bar",
        data: trend.map((x: any) => x.reviews),
        barMaxWidth: 16,
        itemStyle: { borderRadius: [3, 3, 0, 0] },
      },
      {
        name: "困难或忘记次数",
        type: "line",
        data: trend.map((x: any) => x.wrong),
        smooth: 0.2,
      },
    ],
  };
  const categoryItems =
    d.categories?.filter((c: any) => c.total || c.seconds).slice(0, 12) || [];
  return (
    <>
      <PageHead
        title="学习统计"
        actions={
          <div className="analytics-controls">
            <select
              aria-label="统计时间范围"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            >
              <option value={7}>最近 7 天</option>
              <option value={30}>最近 30 天</option>
              <option value={90}>最近 90 天</option>
              <option value={365}>最近一年</option>
            </select>
            <select
              aria-label="统计分类"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">全部分类</option>
              {cats.data?.items
                ?.filter((c: any) => !c.parent_id)
                .map((c: any) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
            </select>
          </div>
        }
      />
      <div className="dashboard-stats">
        {[
          {
            label: "累计复习",
            value: s.review_count,
            unit: "次",
            to: "/workspace/reviews",
          },
          {
            label: "独立学习题目",
            value: s.unique_reviewed,
            unit: "道",
            to: "/workspace/content/question",
          },
          {
            label: "任务完成率",
            value: Math.round((d.task_completion?.ratio || 0) * 100),
            unit: "%",
            to: "/workspace/tasks",
          },
          {
            label: "收藏 / 易错",
            value: `${s.favorites} / ${s.wrong}`,
            unit: "道",
            to: "/workspace/wrong",
          },
        ].map((v) => (
          <Link to={v.to} key={v.label} className="stat-card">
            <span className="stat-label">{v.label}</span>
            <div className="stat-number">
              {v.value}
              <small>{v.unit}</small>
            </div>
            <small className="stat-detail">查看详细记录</small>
          </Link>
        ))}
      </div>
      <section className="panel analytics-activity">
        <div className="panel-head">
          <h2>学习热力图</h2>
          <span className="muted">事件数与学习时长分别统计</span>
        </div>
        <div
          className={
            days <= 90
              ? "analytics-activity-body compact"
              : "analytics-activity-body"
          }
        >
          <Heatmap
            data={d.heatmap}
            weeks={Math.ceil(days / 7) + 1}
            rangeDays={days}
          />
          <div className="analytics-activity-summary">
            <h3>最近 {days} 天的学习节奏</h3>
            <dl>
              <div>
                <dt>有记录的天数</dt>
                <dd>
                  {
                    d.heatmap.filter(
                      (day: { count: number; seconds: number }) =>
                        day.count > 0 || day.seconds > 0,
                    ).length
                  }
                  <small> 天</small>
                </dd>
              </div>
              <div>
                <dt>连续学习</dt>
                <dd>
                  {s.streak}
                  <small> 天</small>
                </dd>
              </div>
              <div>
                <dt>专注时长</dt>
                <dd>
                  {Math.round(s.total_seconds / 60)}
                  <small> 分钟</small>
                </dd>
              </div>
            </dl>
            <p>格子深浅表示学习事件数量；专注时长来自已保存的计时记录。</p>
            <Link className="text-link" to="/workspace/calendar">
              查看学习日程 →
            </Link>
          </div>
        </div>
      </section>
      <Tabs
        group="analytics-period"
        value={period}
        onChange={setPeriod}
        items={[
          { value: "day", label: "按日观察" },
          { value: "week", label: "按周汇总" },
          { value: "month", label: "按月汇总" },
        ]}
      />
      <div
        {...tabPanel("analytics-period", period)}
        className="analytics-charts"
      >
        <section className="panel">
          <div className="panel-head">
            <h2>专注学习时间</h2>
            <Clock size={17} />
          </div>
          <Suspense fallback={<Loading />}>
            <Chart option={line} label="每日学习分钟趋势" />
          </Suspense>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>知识熟练度分布</h2>
            <BookOpen size={17} />
          </div>
          <Suspense fallback={<Loading />}>
            <Chart
              option={{
                tooltip: { trigger: "item", formatter: "{b}：{c} 道" },
                legend: { bottom: 8, type: "scroll" },
                series: [
                  {
                    type: "pie",
                    radius: ["48%", "70%"],
                    center: ["50%", "44%"],
                    avoidLabelOverlap: true,
                    label: { show: false },
                    data: d.mastery || [],
                  },
                ],
              }}
              label="知识熟练度分布"
            />
          </Suspense>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>复习与遗忘趋势</h2>
            <span className="muted">按实际评价记录</span>
          </div>
          <Suspense fallback={<Loading />}>
            <Chart option={reviews} label="复习次数与困难或忘记次数趋势" />
          </Suspense>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>各分类投入时间</h2>
          </div>
          {categoryItems.length ? (
            <Suspense fallback={<Loading />}>
              <Chart
                option={{
                  tooltip: { trigger: "axis" },
                  grid: { left: 100, right: 20, top: 15, bottom: 30 },
                  xAxis: {
                    type: "value",
                    name: "分钟",
                    splitLine: { lineStyle: { color: "#dce2d933" } },
                  },
                  yAxis: {
                    type: "category",
                    data: categoryItems.map((c: any) => c.name),
                  },
                  series: [
                    {
                      type: "bar",
                      barMaxWidth: 16,
                      data: categoryItems.map((c: any) =>
                        Math.round(c.seconds / 60),
                      ),
                      itemStyle: { borderRadius: [0, 3, 3, 0] },
                    },
                  ],
                }}
                label="知识分类学习分钟"
              />
            </Suspense>
          ) : (
            <Empty
              title="从一次专注计时开始"
              description="选择知识分类后，投入的时间会显示在这里。"
            />
          )}
        </section>
      </div>
      {!!d.focus_questions?.length && (
        <section className="panel focus-questions">
          <div className="panel-head">
            <h2>近期需要再练的题目</h2>
          </div>
          <p>所选时段内最近一次自评为“回答困难”或“完全忘记”。</p>
          {d.focus_questions.map(
            (row: {
              id: number;
              title: string;
              rating: number;
              difficult_count: number;
              log_id: number;
            }) => (
              <div key={row.id} className="focus-question-row">
                <div>
                  <strong>{row.title}</strong>
                  <small>
                    最近自评为{row.rating === 1 ? "完全忘记" : "回答困难"} ·
                    本期共 {row.difficult_count} 次困难或忘记
                  </small>
                </div>
                <Link
                  className="text-link"
                  to={`/workspace/practice?question=${row.id}`}
                >
                  再练一次
                </Link>
              </div>
            ),
          )}
        </section>
      )}
      <div className="dashboard-bottom-grid">
        <section className="panel">
          <div className="panel-head">
            <h2>分类掌握程度</h2>
          </div>
          <div style={{ padding: "0 22px 22px" }}>
            {categoryItems.length ? (
              categoryItems.map((c: any) => (
                <Link
                  key={c.id}
                  to={`/workspace/content/question?category_id=${c.id}`}
                  className="goal-row"
                  style={{ padding: "12px 0" }}
                >
                  <div>
                    <strong>{c.name}</strong>
                    <span>
                      {c.mastered}/{c.total} 道
                    </span>
                  </div>
                  <div className="progress-track">
                    <span
                      style={{
                        width:
                          (c.total ? (c.mastered / c.total) * 100 : 0) + "%",
                      }}
                    />
                  </div>
                </Link>
              ))
            ) : (
              <p className="muted">暂无已学习的分类。</p>
            )}
          </div>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>目标与完成情况</h2>
            <Target size={17} />
          </div>
          <div style={{ padding: "0 22px 22px" }}>
            <div className="setting-row">
              <strong>复习完成率</strong>
              <span>
                {Math.round((d.review_completion?.ratio || 0) * 100)}%
              </span>
            </div>
            <div className="setting-row">
              <strong>算法学习笔记</strong>
              <Link to="/workspace/content/algorithm">{s.algorithms} 篇</Link>
            </div>
            <div className="setting-row">
              <strong>面试复盘</strong>
              <Link to="/workspace/content/interview">{s.interviews} 篇</Link>
            </div>
            <div className="setting-row">
              <strong>刷题次数</strong>
              <span>{s.practice_count} 次</span>
            </div>
            <div className="setting-row">
              <strong>完成任务</strong>
              <Link to="/workspace/tasks">
                {s.tasks_done} / {s.tasks_total} 项
              </Link>
            </div>
          </div>
        </section>
      </div>
      <section className="statistics-definitions">
        <h3>这些数字如何计算</h3>
        <p>
          学习事件：笔记、任务与复习等已记录行为；学习时长：专注会话累计秒数，不等同于页面停留时间。复习次数按评价日志计数，独立学习题目按题目
          ID 去重。熟练度是个人掌握评价，FSRS
          卡片状态用于安排复习，二者分别记录。困难或忘记趋势统计「完全忘记」与「回答困难」的评价次数。任务完成率由已完成任务
          / 当前任务总数计算。
        </p>
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            download("/study/export", "study-records.csv").catch(errorToast)
          }
        >
          <Download size={15} />
          导出学习记录 CSV
        </Button>
      </section>
    </>
  );
}
export function StudyPage() {
  const [title, setTitle] = useState(""),
    [category, setCategory] = useState(""),
    [taskId, setTaskId] = useState(""),
    [contentId, setContentId] = useState(""),
    [busy, setBusy] = useState(false),
    [now, setNow] = useState(Date.now()),
    [date, setDate] = useState(todayISO()),
    [reflection, setReflection] = useState(""),
    [edit, setEdit] = useState<any>(null);
  const [relatedOpen, setRelatedOpen] = useState(false);
  const [contentSearch, setContentSearch] = useState("");
  const contentTerm = useDebounce(contentSearch, 250);
  const relatedContent = useQuery<{
    items: { id: number; title: string; kind: string }[];
  }>({
    queryKey: ["study-related-content", contentTerm],
    queryFn: () => api("/content?" + params({ q: contentTerm, page_size: 30 })),
    enabled: relatedOpen,
  });
  const loadedReflection = useRef("");
  const active = useQuery({
    queryKey: ["study-active"],
    queryFn: () => api("/study/active"),
    refetchInterval: 15000,
  });
  const records = useQuery({
    queryKey: ["study-records"],
    queryFn: () => api("/study"),
  });
  const cats = useQuery({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const tasks = useQuery({
    queryKey: ["study-tasks"],
    queryFn: () => api("/tasks?scope=all"),
  });
  const reflections = useQuery({
    queryKey: ["reflection", date],
    queryFn: () => api(`/study/reflections?start=${date}&end=${date}`),
  });
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (reflections.data && loadedReflection.current !== date) {
      setReflection(
        reflections.data.items?.find((r: any) => r.date === date)?.body || "",
      );
      loadedReflection.current = date;
    }
  }, [reflections.data, date]);
  const s = active.data;
  const seconds = Math.min(
    28800,
    (s?.current_seconds || 0) +
      (s?.status === "running"
        ? Math.max(0, Math.floor((now - active.dataUpdatedAt) / 1000))
        : 0),
  );
  async function timerAction(action: string) {
    setBusy(true);
    try {
      if (action === "start")
        await post("/study/start", {
          title: title || "专注学习",
          category_id: category ? Number(category) : null,
          task_id: taskId ? Number(taskId) : null,
          content_id: contentId ? Number(contentId) : null,
        });
      else await post(`/study/${s.id}/${action}`);
      await refresh();
      if (action === "stop") toast("本次学习已记录");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHead
        title="专注与复盘"
        description="开始、暂停、继续。刷新页面后，学习会话依然会保留。"
        actions={
          <Button
            variant="secondary"
            onClick={() =>
              download("/study/export", "study-records.csv").catch(errorToast)
            }
          >
            <Download size={16} />
            导出记录
          </Button>
        }
      />
      <section className={s ? "timer-panel" : "timer-panel timer-panel-idle"}>
        <div className="eyebrow">
          {s?.status === "running"
            ? "FOCUS IN PROGRESS"
            : s?.status === "paused"
              ? "TAKE A BREATH"
              : "READY WHEN YOU ARE"}
        </div>
        {s ? (
          <h2>{s.title || "专注学习"}</h2>
        ) : (
          <div className="form-row">
            <Field label="这次专注什么">
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：梳理 C++ 智能指针"
              />
            </Field>
          </div>
        )}
        <div className="timer-clock" aria-live="off" aria-label="累计学习时间">
          {formatTime(seconds)}
        </div>
        <div className="timer-actions">
          {!s ? (
            <Button busy={busy} onClick={() => void timerAction("start")}>
              <Play size={17} />
              开始专注
            </Button>
          ) : (
            <>
              <Button
                busy={busy}
                onClick={() =>
                  void timerAction(s.status === "running" ? "pause" : "resume")
                }
              >
                {s.status === "running" ? (
                  <Pause size={17} />
                ) : (
                  <Play size={17} />
                )}{" "}
                {s.status === "running" ? "暂停计时" : "继续学习"}
              </Button>
              <Button
                variant="secondary"
                busy={busy}
                onClick={() => void timerAction("stop")}
              >
                <Square size={16} />
                结束学习
              </Button>
            </>
          )}
        </div>
        {!s && (
          <details
            className="study-associations"
            open={relatedOpen}
            onToggle={(e) => setRelatedOpen(e.currentTarget.open)}
          >
            <summary>关联分类、任务或内容（可选）</summary>
            <div className="form-row">
              <Field label="知识分类">
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                >
                  <option value="">未分类</option>
                  {cats.data?.items.map((c: any) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="关联任务">
                <select
                  value={taskId}
                  onChange={(e) => setTaskId(e.target.value)}
                >
                  <option value="">不关联任务</option>
                  {tasks.data?.items
                    ?.filter((t: any) => t.status !== "done")
                    .map((t: any) => (
                      <option key={t.id} value={t.id}>
                        {t.title}
                      </option>
                    ))}
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="搜索题目或笔记">
                <input
                  type="search"
                  value={contentSearch}
                  onChange={(e) => setContentSearch(e.target.value)}
                  placeholder="按标题或关键词查找"
                />
              </Field>
              <Field label="关联内容">
                <select
                  value={contentId}
                  onChange={(e) => setContentId(e.target.value)}
                >
                  <option value="">不关联内容</option>
                  {contentId &&
                    !relatedContent.data?.items.some(
                      (item) => String(item.id) === contentId,
                    ) && (
                      <option value={contentId}>已选内容 #{contentId}</option>
                    )}
                  {relatedContent.data?.items
                    .filter((item) =>
                      ["question", "note", "algorithm"].includes(item.kind),
                    )
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.kind === "question" ? "题目" : "笔记"} ·{" "}
                        {item.title}
                      </option>
                    ))}
                </select>
              </Field>
              {relatedContent.isError && (
                <ErrorState
                  error={relatedContent.error}
                  retry={() => void relatedContent.refetch()}
                />
              )}
            </div>
          </details>
        )}
        <p>
          {s?.capped
            ? "本次会话已达到 8 小时上限，请结束后核对记录。"
            : "学习时长来自服务器计时，可在结束后手动修正。"}
        </p>
      </section>
      <div className="study-bottom-grid">
        <section className="panel">
          <div className="panel-head" style={{ padding: "0 0 20px" }}>
            <h2>每日复盘</h2>
            <input
              type="date"
              aria-label="复盘日期"
              value={date}
              onChange={(e) => {
                loadedReflection.current = "";
                setDate(e.target.value);
              }}
              style={{ width: 150, fontSize: 12 }}
            />
          </div>
          <MarkdownEditor
            value={reflection}
            onChange={setReflection}
            compact
            label="每日复盘"
            minHeight="220px"
          />
          <Button
            style={{ marginTop: 18 }}
            onClick={async () => {
              try {
                await put(`/study/reflections/${date}`, { body: reflection });
                await refresh();
                toast("每日复盘已保存");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            <Save size={15} />
            保存复盘
          </Button>
        </section>
        <section className="panel">
          <h2>最近的专注</h2>
          {records.isLoading ? (
            <Loading />
          ) : records.data?.items?.length ? (
            records.data.items.slice(0, 15).map((r: any) => (
              <div className="study-record" key={r.id}>
                <Clock size={17} />
                <div>
                  <strong>{r.title || "专注学习"}</strong>
                  <small>
                    {dateLabel(r.started_at, true)} ·{" "}
                    {formatTime(r.current_seconds || r.elapsed_seconds)} ·{" "}
                    {r.status === "ended"
                      ? "已结束"
                      : r.status === "paused"
                        ? "暂停中"
                        : "进行中"}
                  </small>
                </div>
                {r.status === "ended" && (
                  <IconButton
                    label="修正学习记录"
                    onClick={() =>
                      setEdit({
                        ...r,
                        minutes: (r.elapsed_seconds / 60).toFixed(1),
                      })
                    }
                  >
                    <Edit3 size={15} />
                  </IconButton>
                )}
              </div>
            ))
          ) : (
            <Empty
              title="一次专注，一个起点"
              description="结束学习后，会话会记录在这里。"
            />
          )}
        </section>
      </div>
      <Modal
        open={!!edit}
        onOpenChange={(v) => !v && setEdit(null)}
        title="修正学习记录"
      >
        {edit && (
          <>
            <Field label="学习主题">
              <input
                value={edit.title}
                onChange={(e) => setEdit({ ...edit, title: e.target.value })}
              />
            </Field>
            <Field label="实际学习分钟">
              <input
                type="number"
                min="0"
                max="480"
                step="0.1"
                value={edit.minutes}
                onChange={(e) => setEdit({ ...edit, minutes: e.target.value })}
              />
            </Field>
            <Field label="记录备注">
              <textarea
                rows={4}
                value={edit.note || ""}
                onChange={(e) => setEdit({ ...edit, note: e.target.value })}
              />
            </Field>
            <Button
              onClick={async () => {
                try {
                  await patch(`/study/${edit.id}`, {
                    title: edit.title,
                    elapsed_seconds: Math.round(Number(edit.minutes) * 60),
                    note: edit.note || "",
                  });
                  setEdit(null);
                  await refresh();
                  toast("学习记录已修正，统计已更新");
                } catch (e) {
                  errorToast(e);
                }
              }}
            >
              保存修正
            </Button>
          </>
        )}
      </Modal>
    </>
  );
}
