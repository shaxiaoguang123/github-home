import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  BookOpen,
  Clock,
  Flame,
  Check,
  Plus,
  Upload,
  Feather,
  Layers,
  Target,
  RotateCcw,
  Sparkles,
  ArrowUpRight,
  Microscope,
} from "lucide-react";
import { api, patch, post, refresh } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import {
  Button,
  PageHead,
  Badge,
  Empty,
  Loading,
  ErrorState,
} from "../components/ui";
import Heatmap from "../components/charts/Heatmap";
import { AnimatedNumber, Reveal } from "../components/motion";
import { dateLabel } from "../lib/hooks";
interface ResumeItem { id: number; title: string }
interface Workbench {
  review_import: ResumeItem | null;
  recent_note: ResumeItem | null;
  recent_research: ResumeItem | null;
}
export default function Dashboard() {
  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api("/settings"),
  });
  const range = Math.max(
    1,
    Math.min(365, Number(settings?.dashboard_range) || 365),
  );
  const q = useQuery({
    queryKey: ["analytics", range],
    queryFn: () => api(`/analytics?days=${range}`),
  });
  const work = useQuery({
    queryKey: ["workbench"],
    queryFn: () => api<Workbench>("/analytics/workbench"),
    refetchOnMount: "always",
  });
  const interviews = useQuery({
    queryKey: ["dashboard-interviews"],
    queryFn: () => api("/content?kind=interview&page_size=3"),
    enabled:
      !settings?.dashboard_modules ||
      settings.dashboard_modules.includes("recent"),
  });
  const [seeding, setSeeding] = useState(false);
  async function seed() {
    setSeeding(true);
    try {
      await post("/admin/seed-demo");
      await refresh();
      toast("原创演示内容已创建，可编辑或删除");
    } catch (e) {
      errorToast(e);
    } finally {
      setSeeding(false);
    }
  }
  if (q.isLoading) return <Loading />;
  if (q.isError) return <ErrorState error={q.error} />;
  const d = q.data,
    s = d.summary;
  const modules = settings?.dashboard_modules || [
    "today",
    "reviews",
    "heatmap",
    "goals",
    "recent",
  ];
  const show = (key: string) => modules.includes(key);
  const order = (key: string) => ({
    order: modules.indexOf(key),
    gridColumn:
      (settings?.dashboard_sizes?.[key] ||
        (key === "heatmap" ? "wide" : "normal")) === "wide"
        ? "1 / -1"
        : undefined,
  });
  const today = new Intl.DateTimeFormat("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "long",
    timeZone: settings?.timezone || "Asia/Shanghai",
  }).format(new Date());
  return (
    <>
      <PageHead
        eyebrow={today}
        title="学习工作台"
        actions={
          <>
            <Button asChild>
              <Link to="/workspace/import">
                <Upload size={16} />
                导入资料
              </Link>
            </Button>
            <Button variant="secondary" asChild>
              <Link to="/workspace/new/note">
                <Plus size={16} />
                写笔记
              </Link>
            </Button>
            <Button variant="secondary" asChild>
              <Link to="/workspace/new/question">
                <BookOpen size={16} />
                新建题目
              </Link>
            </Button>
          </>
        }
      />
      <section className="resume-work" aria-label="继续学习">
        {work.isLoading ? <Loading /> : work.isError ? <ErrorState error={work.error} retry={() => void work.refetch()} /> : work.data && [
          { label: "个人题库", icon: BookOpen, title: work.data.review_import?.title || "打开个人题库",
            action: work.data.review_import ? "继续校对" : "查看题目",
            url: work.data.review_import ? `/workspace/import/${work.data.review_import.id}` : "/workspace/content/question" },
          { label: "知识笔记", icon: Feather, title: work.data.recent_note?.title || "创建第一篇技术笔记",
            action: work.data.recent_note ? "继续编辑" : "写笔记",
            url: work.data.recent_note ? `/workspace/editor/${work.data.recent_note.id}` : "/workspace/new/note" },
          { label: "AI 研究与学习", icon: Microscope, title: work.data.recent_research?.title || "打开研究工作台",
            action: work.data.recent_research ? "查看研究" : "选择资料",
            url: work.data.recent_research ? `/workspace/research?run=${work.data.recent_research.id}` : "/workspace/research" },
        ].map(item => (
          <Link className="resume-row" key={item.label} to={item.url}>
            <span className="resume-label"><item.icon size={17} />{item.label}</span>
            <strong>{item.title}</strong><span className="resume-action">{item.action}<ArrowUpRight size={15} /></span>
          </Link>
        ))}
      </section>
      <div className="dashboard-stats">
        {[
          {
            label: "今日学习",
            value: Math.round(s.today_seconds / 60),
            unit: "分钟",
            icon: Clock,
            detail: "专注与复盘",
            to: "/workspace/study",
          },
          {
            label: "到期复习",
            value: s.due,
            unit: "道",
            icon: RotateCcw,
            detail: `逾期 ${s.overdue} 道`,
            to: "/workspace/reviews",
          },
          {
            label: "持续学习",
            value: s.streak,
            unit: "天",
            icon: Flame,
            detail: "连续活跃日",
          },
          {
            label: "已掌握知识",
            value: s.mastered,
            unit: "道",
            icon: BookOpen,
            detail: `共 ${s.questions} 道题目`,
            to: "/workspace/content/question",
          },
        ].map((stat, i) => (
          <Reveal key={stat.label} delay={i * 0.04}>
            <div className="stat-card">
              <div className="stat-label">
                {stat.label}
                <stat.icon size={17} />
              </div>
              <div className="stat-number">
                <AnimatedNumber value={stat.value || 0} />
                <small>{stat.unit}</small>
              </div>
              {stat.to ? (
                <Link to={stat.to} className="stat-detail">
                  {stat.detail}
                </Link>
              ) : (
                <span className="stat-detail">{stat.detail}</span>
              )}
            </div>
          </Reveal>
        ))}
      </div>
      <div className="dashboard-modules">
        {show("today") && (
          <section className="panel today-panel" style={order("today")}>
            <div className="panel-head">
              <h2>今日任务</h2>
              <Link to="/workspace/tasks" className="text-link">
                全部任务
              </Link>
            </div>
            <div className="task-summary">
              <span>
                {d.tasks?.length || 0} 项待办 · 包含到期与尚未安排日期的任务
              </span>
            </div>
            {d.tasks?.length ? (
              <div className="task-list">
                {d.tasks.slice(0, 5).map((t: any) => (
                  <div
                    className={`task-row ${t.status === "done" ? "completed" : ""}`}
                    key={t.id}
                  >
                    <button
                      className="task-check"
                      aria-label={`完成任务 ${t.title}`}
                      onClick={async () => {
                        try {
                          await patch(`/tasks/${t.id}`, {
                            status: t.status === "done" ? "todo" : "done",
                          });
                          await refresh();
                          toast(
                            t.status === "done"
                              ? "任务已重新打开"
                              : "又完成了一件事",
                          );
                        } catch (e) {
                          errorToast(e);
                        }
                      }}
                    >
                      {t.status === "done" && <Check size={14} />}
                    </button>
                    <div>
                      <strong>{t.title}</strong>
                      <small>
                        {t.estimated_minutes} 分钟 ·{" "}
                        {t.priority === "high" ? "高优先级" : "按自己的节奏"}
                      </small>
                    </div>
                    <Badge>
                      {t.status === "done"
                        ? "已完成"
                        : t.status === "doing"
                          ? "进行中"
                          : "待开始"}
                    </Badge>
                  </div>
                ))}
              </div>
            ) : (
              <Empty
                title="今天没有待办任务"
                action={
                  <Button asChild variant="secondary" size="sm">
                    <Link to="/workspace/tasks">
                      <Plus size={14} />
                      新建任务
                    </Link>
                  </Button>
                }
              />
            )}
          </section>
        )}
        {show("reviews") && (
          <section className="panel dashboard-practice" style={order("reviews")}>
            <div className="panel-head"><h2>练习与复习</h2><Layers size={18} /></div>
            <p>今天有 <strong>{s.due}</strong> 道到期题目，其中 {s.overdue} 道已逾期。</p>
            <div className="button-row">
              <Button asChild><Link to="/workspace/reviews">进入复习队列</Link></Button>
              <Button asChild variant="secondary"><Link to="/workspace/practice">开始一轮练习</Link></Button>
            </div>
          </section>
        )}
        {show("heatmap") && (
          <section className="panel activity-panel" style={order("heatmap")}>
            <div className="panel-head">
              <div>
                <h2>学习活动</h2>
              </div>
              <span className="muted">
                {range === 365 ? "最近一年" : `最近 ${range} 天`}
              </span>
            </div>
            <Heatmap
              data={d.heatmap}
              weeks={Math.ceil(range / 7) + 1}
              rangeDays={range}
            />
            <div className="heatmap-summary">
              <span>
                累计 {d.heatmap?.filter((v: any) => v.count > 0).length || 0}{" "}
                个活跃日
              </span>
              <Link to="/workspace/analytics" className="text-link">
                查看学习统计
              </Link>
            </div>
          </section>
        )}
        {show("goals") && (
          <section className="panel" style={order("goals")}>
            <div className="panel-head">
              <h2>进行中的计划</h2>
              <Link to="/workspace/plans" className="text-link">
                学习计划
              </Link>
            </div>
            {d.goals?.length ? (
              [
                ...d.goals
                  .filter((goal: any) => goal.kind === "long")
                  .slice(0, 2),
                ...d.goals
                  .filter((goal: any) => goal.kind === "short")
                  .slice(0, 2),
              ].map((g: any) => (
                <Link to="/workspace/plans" className="goal-row" key={g.id}>
                  <div>
                    <Target size={18} />
                    <strong>{g.title}</strong>
                    <span>{Math.round(g.progress || 0)}%</span>
                  </div>
                  <div className="progress-track">
                    <span style={{ width: `${g.progress || 0}%` }} />
                  </div>
                  <small>
                    {g.kind === "long" ? "长期目标" : "短期计划"} ·{" "}
                    {g.total_tasks
                      ? `${g.completed_tasks} / ${g.total_tasks} 项任务`
                      : `${g.milestone_completed || 0} / ${g.milestone_total || 0} 个里程碑`}
                  </small>
                </Link>
              ))
            ) : (
              <Empty
                title="暂无学习计划"
                action={
                  <Button asChild variant="ghost">
                    <Link to="/workspace/plans">创建学习计划</Link>
                  </Button>
                }
              />
            )}
          </section>
        )}
        {show("recent") && (
          <section className="panel" style={order("recent")}>
            <div className="panel-head">
              <h2>最近的学习</h2>
              <Feather size={18} />
            </div>
            {d.recent?.length ? (
              <div className="activity-list">
                {d.recent.slice(0, 5).map((e: any) => (
                  <div key={e.id}>
                    <span className="activity-dot" />
                    <div>
                      <strong>
                        {e.data?.title ||
                          e.title ||
                          e.description ||
                          (
                            {
                              review: "完成一次复习",
                              practice: "完成一次练习",
                              task_completed: "完成一项任务",
                              content_created: "创建知识记录",
                              content_updated: "更新知识记录",
                              study: "完成专注学习",
                            } as Record<string, string>
                          )[e.kind] ||
                          "记录了一次学习活动"}
                      </strong>
                      <small>{dateLabel(e.created_at, true)}</small>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <Empty
                title="暂无学习记录"
                description="创建笔记、完成任务或开始一次复习。"
              />
            )}
            {interviews.data?.items?.length > 0 && (
              <div className="dashboard-interviews">
                <h3>最近面试总结</h3>
                {interviews.data.items.map((item: any) => (
                  <Link key={item.id} to={`/workspace/editor/${item.id}`}>
                    <span>{item.title}</span>
                    <small>{dateLabel(item.updated_at)}</small>
                  </Link>
                ))}
              </div>
            )}
          </section>
        )}
      </div>
      {s.questions === 0 && s.notes === 0 && (
        <section className="onboarding-banner">
          <Sparkles size={25} />
          <div>
            <h3>添加演示资料</h3>
            <p>直接创建内容，或载入明确标记的原创演示资料，熟悉整个工作流。</p>
          </div>
          <Button
            variant="secondary"
            busy={seeding}
            onClick={() => void seed()}
          >
            载入原创演示资料
          </Button>
        </section>
      )}
    </>
  );
}
