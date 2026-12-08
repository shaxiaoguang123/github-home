import { useState, useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import {
  Plus,
  Check,
  Target,
  Edit3,
  Trash2,
  LayoutList,
  Columns3,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { api, ApiError, post, patch, del, refresh, params } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { dateLabel, todayISO } from "../lib/hooks";
import {
  Button,
  IconButton,
  PageHead,
  Field,
  Modal,
  Badge,
  Empty,
  Loading,
  ErrorState,
  Tabs,
  tabPanel,
  cn,
} from "../components/ui";
import { MarkdownEditor } from "../components/markdown/Editor";
import { Markdown } from "../components/markdown/Renderer";
import {
  MilestoneEditor,
  normalizeMilestones,
  RelatedContentPicker,
  RelatedContentLinks,
} from "../components/PlanDetails";
const priorityLabels: Record<string, string> = {
  low: "低优先级",
  medium: "常规优先级",
  high: "高优先级",
};
const statuses: Record<string, string> = {
  todo: "待开始",
  doing: "进行中",
  done: "已完成",
};
export function PlansPage() {
  const [kind, setKind] = useState("long"),
    [edit, setEdit] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [milestoneBusy, setMilestoneBusy] = useState<number | null>(null),
    [remove, setRemove] = useState<number | null>(null);
  const q = useQuery({ queryKey: ["plans"], queryFn: () => api("/plans") });
  const cats = useQuery({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  function create() {
    setEdit({
      title: "",
      kind,
      body: "",
      reflection: "",
      parent_id: null,
      category_id: null,
      start_date: "",
      end_date: "",
      priority: "medium",
      status: "active",
      visibility: "private",
      extra: {},
    });
  }
  async function save() {
    setBusy(true);
    try {
      const keys = [
        "title",
        "kind",
        "body",
        "reflection",
        "parent_id",
        "category_id",
        "start_date",
        "end_date",
        "priority",
        "status",
        "visibility",
        "extra",
      ];
      const data = Object.fromEntries(
        keys.map((k) => [
          k,
          ["start_date", "end_date"].includes(k) && !edit[k] ? null : edit[k],
        ]),
      );
      data.extra = {
        ...edit.extra,
        milestones: normalizeMilestones(edit.extra?.milestones)
          .filter((milestone) => milestone.title.trim())
          .map((milestone) => ({
            ...milestone,
            title: milestone.title.trim(),
          })),
      };
      await (edit.id ? patch(`/plans/${edit.id}`, data) : post("/plans", data));
      setEdit(null);
      await refresh();
      toast("学习计划已保存");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  const plans = q.data?.items || [];
  const filtered = plans.filter((p: any) => p.kind === kind);
  function change(k: string, v: any) {
    setEdit((d: any) => ({ ...d, [k]: v }));
  }
  async function toggleMilestone(plan: any, id: string, completed: boolean) {
    if (milestoneBusy !== null) return;
    setMilestoneBusy(plan.id);
    try {
      await patch(`/plans/${plan.id}`, {
        extra: {
          ...plan.extra,
          milestones: normalizeMilestones(plan.extra?.milestones).map((item) =>
            item.id === id ? { ...item, completed } : item,
          ),
        },
      });
      await refresh();
      toast(completed ? "里程碑已完成" : "里程碑已重新打开");
    } catch (error) {
      errorToast(error);
    } finally {
      setMilestoneBusy(null);
    }
  }
  return (
    <>
      <PageHead
        title="学习计划"
        actions={
          <Button onClick={create}>
            <Plus size={16} />
            新建计划
          </Button>
        }
      />
      <Tabs
        group="plans"
        value={kind}
        onChange={setKind}
        items={[
          {
            value: "long",
            label: "长期计划",
            count: plans.filter((p: any) => p.kind === "long").length,
          },
          {
            value: "short",
            label: "短期计划",
            count: plans.filter((p: any) => p.kind === "short").length,
          },
        ]}
      />
      <div {...tabPanel("plans", kind)}>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <ErrorState error={q.error} />
        ) : !filtered.length ? (
          <Empty
            title="从一个值得投入的目标开始"
            description="为它设定周期，再拆成可以完成的小任务。"
            action={
              <Button variant="secondary" onClick={create}>
                创建学习计划
              </Button>
            }
          />
        ) : (
          <div className="plans-layout">
            {filtered.map((p: any) => (
              <motion.article layout key={p.id} className="plan-card">
                <div className="plan-card-top">
                  <Target size={23} strokeWidth={1.4} />
                  <div className="row-actions">
                    <Badge
                      tone={p.status === "completed" ? "green" : "neutral"}
                    >
                      {p.status === "completed"
                        ? "已完成"
                        : p.status === "archived"
                          ? "已归档"
                          : "进行中"}
                    </Badge>
                    <IconButton label="编辑计划" onClick={() => setEdit(p)}>
                      <Edit3 size={15} />
                    </IconButton>
                    <IconButton
                      label="删除计划"
                      onClick={() => setRemove(p.id)}
                    >
                      <Trash2 size={15} />
                    </IconButton>
                  </div>
                </div>
                <h2>{p.title}</h2>
                <p>
                  {p.body?.replace(/[#*`]/g, "").slice(0, 160) ||
                    "把目标拆成小步骤，开始积累。"}
                </p>
                {p.parent_id && (
                  <small className="muted">
                    上级目标：
                    {plans.find((a: any) => a.id === p.parent_id)?.title || "—"}
                  </small>
                )}
                <div className="plan-card-progress">
                  <span>
                    {p.total_tasks
                      ? `${p.completed_tasks} / ${p.total_tasks} 项任务`
                      : `${p.milestone_completed || 0} / ${p.milestone_total || 0} 个里程碑`}
                  </span>
                  <strong>{Math.round(p.progress || 0)}%</strong>
                </div>
                <div className="progress-track">
                  <span style={{ width: `${p.progress || 0}%` }} />
                </div>
                {normalizeMilestones(p.extra?.milestones).length > 0 && (
                  <ul className="milestone-list">
                    {normalizeMilestones(p.extra?.milestones).map((item) => (
                      <li
                        key={item.id}
                        className={item.completed ? "completed" : ""}
                      >
                        <label>
                          <input
                            type="checkbox"
                            checked={item.completed}
                            disabled={milestoneBusy === p.id}
                            onChange={(event) =>
                              void toggleMilestone(
                                p,
                                item.id,
                                event.target.checked,
                              )
                            }
                          />
                          <span>{item.title}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
                <RelatedContentLinks
                  ids={[
                    ...new Set<number>([
                      ...(p.extra?.related_note_ids || []),
                      ...(p.extra?.related_question_ids || []),
                      ...(p.extra?.related_content_ids || []),
                    ]),
                  ]}
                />
                {p.reflection && (
                  <details className="plan-reflection">
                    <summary>阅读阶段复盘</summary>
                    <Markdown content={p.reflection} />
                  </details>
                )}
                <div className="plan-card-meta">
                  <Badge>{priorityLabels[p.priority]}</Badge>
                  <Badge>
                    {p.visibility === "public" ? "公开路线" : "私人计划"}
                  </Badge>
                  {p.extra?.period && <Badge>{p.extra.period}</Badge>}
                </div>
                <div className="plan-card-footer">
                  <span>
                    {p.start_date ? dateLabel(p.start_date) : "未设开始日期"} —{" "}
                    {p.end_date ? dateLabel(p.end_date) : "持续学习"}
                  </span>
                  <Link
                    className="text-link"
                    to={`/workspace/tasks?plan=${p.id}`}
                  >
                    查看任务
                  </Link>
                </div>
              </motion.article>
            ))}
          </div>
        )}
      </div>
      <Modal
        open={!!edit}
        onOpenChange={(v) => !v && setEdit(null)}
        title={edit?.id ? "编辑学习计划" : "新建学习计划"}
        wide
      >
        {edit && (
          <>
            <div className="form-row">
              <Field label="计划标题">
                <input
                  value={edit.title}
                  onChange={(e) => change("title", e.target.value)}
                  autoFocus
                />
              </Field>
              <Field label="计划类型">
                <select
                  value={edit.kind}
                  onChange={(e) => change("kind", e.target.value)}
                >
                  <option value="long">长期计划</option>
                  <option value="short">短期计划</option>
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="周期">
                <select
                  value={edit.extra?.period || ""}
                  onChange={(e) =>
                    change("extra", { ...edit.extra, period: e.target.value })
                  }
                >
                  <option value="">自定义周期</option>
                  <option value="年度">年度</option>
                  <option value="季度">季度</option>
                  <option value="月度">月度</option>
                  <option value="每周">每周</option>
                  <option value="每日">每日</option>
                  <option value="阶段目标">阶段目标</option>
                </select>
              </Field>
              <Field label="上级目标">
                <select
                  value={edit.parent_id || ""}
                  onChange={(e) =>
                    change("parent_id", Number(e.target.value) || null)
                  }
                >
                  <option value="">独立计划</option>
                  {plans
                    .filter((p: any) => p.id !== edit.id)
                    .map((p: any) => (
                      <option key={p.id} value={p.id}>
                        {p.title}
                      </option>
                    ))}
                </select>
              </Field>
              <Field label="知识分类">
                <select
                  value={edit.category_id || ""}
                  onChange={(e) =>
                    change("category_id", Number(e.target.value) || null)
                  }
                >
                  <option value="">未分类</option>
                  {cats.data?.items?.map((c: any) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="开始日期">
                <input
                  type="date"
                  value={edit.start_date || ""}
                  onChange={(e) => change("start_date", e.target.value)}
                />
              </Field>
              <Field label="截止日期">
                <input
                  type="date"
                  value={edit.end_date || ""}
                  onChange={(e) => change("end_date", e.target.value)}
                />
              </Field>
              <Field label="优先级">
                <select
                  value={edit.priority}
                  onChange={(e) => change("priority", e.target.value)}
                >
                  {Object.entries(priorityLabels).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="目标描述">
              <MarkdownEditor
                compact
                value={edit.body}
                onChange={(v) => change("body", v)}
                label="目标描述"
                minHeight="150px"
              />
            </Field>
            <Field label="阶段复盘">
              <MarkdownEditor
                compact
                value={edit.reflection || ""}
                onChange={(v) => change("reflection", v)}
                label="阶段复盘"
                minHeight="110px"
              />
            </Field>
            <MilestoneEditor
              value={edit.extra?.milestones}
              onChange={(milestones) =>
                change("extra", { ...edit.extra, milestones })
              }
            />
            <div className="form-row related-pickers">
              <RelatedContentPicker
                kind="note"
                ids={edit.extra?.related_note_ids || []}
                onChange={(ids) =>
                  change("extra", { ...edit.extra, related_note_ids: ids })
                }
              />
              <RelatedContentPicker
                kind="question"
                ids={edit.extra?.related_question_ids || []}
                onChange={(ids) =>
                  change("extra", { ...edit.extra, related_question_ids: ids })
                }
              />
            </div>
            <div className="form-row">
              <Field label="计划状态">
                <select
                  value={edit.status}
                  onChange={(e) => change("status", e.target.value)}
                >
                  <option value="active">进行中</option>
                  <option value="completed">已完成</option>
                  <option value="archived">已归档</option>
                </select>
              </Field>
              <Field label="公开权限">
                <select
                  value={edit.visibility}
                  onChange={(e) => change("visibility", e.target.value)}
                >
                  <option value="private">私有</option>
                  <option value="public">公开</option>
                </select>
              </Field>
            </div>
            <div className="modal-actions">
              <Button variant="secondary" onClick={() => setEdit(null)}>
                取消
              </Button>
              <Button
                busy={busy}
                disabled={!edit.title.trim()}
                onClick={() => void save()}
              >
                保存计划
              </Button>
            </div>
          </>
        )}
      </Modal>
      <Modal
        open={!!remove}
        onOpenChange={(v) => !v && setRemove(null)}
        title="删除这个计划？"
        description="关联任务和子计划会保留，并归入上一级计划。"
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setRemove(null)}>
            取消
          </Button>
          <Button
            variant="danger"
            onClick={async () => {
              try {
                await del(`/plans/${remove}`);
                setRemove(null);
                await refresh();
                toast("计划已删除");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            确认删除计划
          </Button>
        </div>
      </Modal>
    </>
  );
}
function refreshTaskViews() {
  return refresh(
    "tasks",
    "task-detail",
    "overview",
    "calendar-tasks",
    "study-tasks",
    "plans",
    "public-plans",
    "analytics",
    "public-analytics",
    "search",
    "audit",
  );
}
export function TasksPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPlan = searchParams.get("plan") || "";
  const targetId = Number(searchParams.get("task")) || null;
  const openedTarget = useRef<number | null>(null);
  const [scope, setScope] = useState(initialPlan || targetId ? "all" : "today"),
    [view, setView] = useState("list"),
    [plan, setPlan] = useState(initialPlan),
    [edit, setEdit] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [remove, setRemove] = useState<number | null>(null);
  const q = useQuery({
    queryKey: ["tasks", scope, plan],
    queryFn: () =>
      api(
        `/tasks?${params({ scope: scope === "done" ? "all" : scope, plan_id: plan, status: scope === "done" ? "done" : undefined })}`,
      ),
  });
  const plans = useQuery({ queryKey: ["plans"], queryFn: () => api("/plans") });
  const cats = useQuery({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const presets = useQuery({
    queryKey: ["practice-presets"],
    queryFn: () => api<{ id: number; name: string }[]>("/v3/practice/presets"),
  });
  const target = useQuery({
    queryKey: ["task-detail", targetId],
    queryFn: () => api(`/tasks/${targetId}`),
    enabled: !!targetId,
    retry: false,
  });
  useEffect(() => {
    if (targetId && target.data && openedTarget.current !== targetId) {
      setEdit(target.data);
      openedTarget.current = targetId;
    }
    if (!targetId) openedTarget.current = null;
  }, [targetId, target.data]);
  function closeEditor() {
    setEdit(null);
    if (searchParams.has("task")) {
      const next = new URLSearchParams(searchParams);
      next.delete("task");
      setSearchParams(next, { replace: true });
    }
  }
  const [dragId, setDragId] = useState<number | null>(null);
  const tasks = q.data?.items || [];
  function create() {
    setEdit({
      title: "",
      body: "",
      plan_id: plan ? Number(plan) : null,
      parent_id: null,
      content_id: null,
      category_id: null,
      status: "todo",
      priority: "medium",
      due_date: todayISO(),
      estimated_minutes: 25,
      recurrence: null,
      sort_order: 0,
    });
  }
  async function save() {
    setBusy(true);
    try {
      const keys = [
        "title",
        "body",
        "plan_id",
        "parent_id",
        "content_id",
        "preset_id",
        "category_id",
        "status",
        "priority",
        "due_date",
        "estimated_minutes",
        "recurrence",
        "sort_order",
      ];
      const data = Object.fromEntries(
        keys.map((k) => [k, k === "due_date" && !edit[k] ? null : edit[k]]),
      );
      await (edit.id ? patch(`/tasks/${edit.id}`, data) : post("/tasks", data));
      closeEditor();
      await refreshTaskViews();
      toast("任务已保存");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  async function status(t: any, value: string) {
    try {
      await patch(`/tasks/${t.id}`, { status: value });
      await refreshTaskViews();
      toast(value === "done" ? "又完成了一件事" : "任务状态已更新");
    } catch (e) {
      errorToast(e);
    }
  }
  function change(k: string, v: any) {
    setEdit((e: any) => ({ ...e, [k]: v }));
  }
  return (
    <>
      <PageHead
        title="学习任务"
        actions={
          <>
            <Button
              variant="secondary"
              onClick={() => setView(view === "list" ? "board" : "list")}
            >
              {view === "list" ? (
                <Columns3 size={16} />
              ) : (
                <LayoutList size={16} />
              )}{" "}
              {view === "list" ? "看板视图" : "列表视图"}
            </Button>
            <Button onClick={create}>
              <Plus size={16} />
              新建任务
            </Button>
          </>
        }
      />
      {target.isError &&
        (target.error instanceof ApiError && target.error.status === 404 ? (
          <p role="status">
            此任务已不存在。{" "}
            <Button variant="ghost" onClick={closeEditor}>
              返回任务列表
            </Button>
          </p>
        ) : (
          <ErrorState
            error={target.error}
            retry={() => void target.refetch()}
          />
        ))}
      <div className="task-views">
        <Tabs
          group="tasks"
          value={scope}
          onChange={setScope}
          items={[
            { value: "today", label: "今日任务" },
            { value: "upcoming", label: "即将到期" },
            { value: "overdue", label: "已逾期" },
            { value: "all", label: "全部任务" },
            { value: "done", label: "已完成" },
          ]}
        />
        <select
          aria-label="筛选学习计划"
          value={plan}
          onChange={(e) => setPlan(e.target.value)}
        >
          <option value="">所有计划</option>
          {plans.data?.items?.map((p: any) => (
            <option key={p.id} value={p.id}>
              {p.title}
            </option>
          ))}
        </select>
      </div>
      <div {...tabPanel("tasks", scope)}>
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <ErrorState error={q.error} />
        ) : !tasks.length ? (
          <Empty
            title="给自己留一个清晰的下一步"
            description="从一道题、一段阅读或一篇笔记开始。"
            action={
              <Button variant="secondary" onClick={create}>
                创建今日任务
              </Button>
            }
          />
        ) : view === "list" ? (
          <div className="task-work-list">
            {tasks.map((t: any) => (
              <motion.div
                layout
                key={t.id}
                className={cn("task-row", t.status === "done" && "completed")}
              >
                <button
                  className="task-check"
                  aria-label={`完成任务 ${t.title}`}
                  onClick={() =>
                    void status(t, t.status === "done" ? "todo" : "done")
                  }
                >
                  {t.status === "done" && <Check size={14} />}
                </button>
                <div className="task-row-content">
                  <strong>{t.title}</strong>
                  <small>
                    {t.due_date ? dateLabel(t.due_date) : "无截止日期"} ·{" "}
                    {t.estimated_minutes} 分钟 · {priorityLabels[t.priority]}
                    {t.recurrence
                      ? ` · ${t.recurrence === "daily" ? "每天" : "每周"}重复`
                      : ""}
                    {t.parent_id ? " · 子任务" : ""}
                  </small>
                </div>
                <select
                  aria-label={`任务状态 ${t.title}`}
                  value={t.status}
                  onChange={(e) => void status(t, e.target.value)}
                >
                  {Object.entries(statuses).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <div className="row-actions">
                  <IconButton label="编辑任务" onClick={() => setEdit(t)}>
                    <Edit3 size={15} />
                  </IconButton>
                  <IconButton label="删除任务" onClick={() => setRemove(t.id)}>
                    <Trash2 size={15} />
                  </IconButton>
                </div>
              </motion.div>
            ))}
          </div>
        ) : (
          <div className="kanban-board">
            {Object.entries(statuses).map(([key, label]) => (
              <section
                key={key}
                className="kanban-column"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  const task = tasks.find((t: any) => t.id === dragId);
                  if (task) void status(task, key);
                  setDragId(null);
                }}
              >
                <div className="kanban-head">
                  <strong>{label}</strong>
                  <small>
                    {tasks.filter((t: any) => t.status === key).length}
                  </small>
                </div>
                {tasks
                  .filter((t: any) => t.status === key)
                  .map((t: any) => (
                    <motion.article
                      layout
                      className="kanban-card"
                      key={t.id}
                      draggable
                      onDragStart={() => setDragId(t.id)}
                      onDragEnd={() => setDragId(null)}
                    >
                      <h3>{t.title}</h3>
                      <p>
                        {dateLabel(t.due_date)} · {t.estimated_minutes} 分钟
                      </p>
                      <div className="row-actions">
                        <Badge
                          tone={t.priority === "high" ? "amber" : "neutral"}
                        >
                          {priorityLabels[t.priority]}
                        </Badge>
                        <select
                          aria-label={`移动任务 ${t.title}`}
                          value={t.status}
                          onChange={(e) => void status(t, e.target.value)}
                        >
                          {Object.entries(statuses).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                        <IconButton label="编辑任务" onClick={() => setEdit(t)}>
                          <Edit3 size={14} />
                        </IconButton>
                      </div>
                    </motion.article>
                  ))}
              </section>
            ))}
          </div>
        )}
      </div>
      <Modal
        open={!!edit}
        onOpenChange={(v) => !v && closeEditor()}
        title={edit?.id ? "编辑学习任务" : "新建学习任务"}
        wide
      >
        {edit && (
          <>
            <Field label="任务标题">
              <input
                value={edit.title}
                onChange={(e) => change("title", e.target.value)}
                autoFocus
              />
            </Field>
            <div className="form-row">
              <Field label="关联计划">
                <select
                  value={edit.plan_id || ""}
                  onChange={(e) =>
                    change("plan_id", Number(e.target.value) || null)
                  }
                >
                  <option value="">独立任务</option>
                  {plans.data?.items?.map((p: any) => (
                    <option key={p.id} value={p.id}>
                      {p.title}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="上级任务">
                <select
                  value={edit.parent_id || ""}
                  onChange={(e) =>
                    change("parent_id", Number(e.target.value) || null)
                  }
                >
                  <option value="">无上级任务</option>
                  {tasks
                    .filter((t: any) => t.id !== edit.id)
                    .map((t: any) => (
                      <option key={t.id} value={t.id}>
                        {t.title}
                      </option>
                    ))}
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="截止日期">
                <input
                  type="date"
                  value={edit.due_date || ""}
                  onChange={(e) => change("due_date", e.target.value)}
                />
              </Field>
              <Field label="预计学习分钟">
                <input
                  type="number"
                  min="1"
                  max="1440"
                  value={edit.estimated_minutes}
                  onChange={(e) =>
                    change("estimated_minutes", Number(e.target.value))
                  }
                />
              </Field>
              <Field label="重复规则">
                <select
                  value={edit.recurrence || ""}
                  onChange={(e) => change("recurrence", e.target.value || null)}
                >
                  <option value="">不重复</option>
                  <option value="daily">每天</option>
                  <option value="weekly">每周</option>
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="优先级">
                <select
                  value={edit.priority}
                  onChange={(e) => change("priority", e.target.value)}
                >
                  {Object.entries(priorityLabels).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="任务状态">
                <select
                  value={edit.status}
                  onChange={(e) => change("status", e.target.value)}
                >
                  {Object.entries(statuses).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="知识分类">
                <select
                  value={edit.category_id || ""}
                  onChange={(e) =>
                    change("category_id", Number(e.target.value) || null)
                  }
                >
                  <option value="">未分类</option>
                  {cats.data?.items?.map((c: any) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="练习方案">
              <select
                value={edit.preset_id || ""}
                onChange={(e) =>
                  change("preset_id", Number(e.target.value) || null)
                }
              >
                <option value="">不关联</option>
                {presets.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </Field>
            {!!edit.preset_id && (
              <Link to={"/workspace/practice?preset=" + edit.preset_id}>
                按此方案练习
              </Link>
            )}
            <Field label="关联笔记、项目或题目 ID">
              <input
                type="number"
                min="1"
                value={edit.content_id || ""}
                onChange={(e) =>
                  change("content_id", Number(e.target.value) || null)
                }
              />
            </Field>
            {!!edit.content_id && (
              <Link
                to={`/workspace/editor/${edit.content_id}`}
                className="text-link"
              >
                打开关联内容 #{edit.content_id}
              </Link>
            )}
            <Field label="任务备注">
              <MarkdownEditor
                compact
                value={edit.body}
                onChange={(v) => change("body", v)}
                label="任务备注"
                minHeight="140px"
              />
            </Field>
            <div className="modal-actions">
              <Button variant="secondary" onClick={closeEditor}>
                取消
              </Button>
              <Button
                busy={busy}
                disabled={!edit.title.trim()}
                onClick={() => void save()}
              >
                保存任务
              </Button>
            </div>
          </>
        )}
      </Modal>
      <Modal
        open={!!remove}
        onOpenChange={(v) => !v && setRemove(null)}
        title="删除这个任务？"
        description="已完成的学习记录会继续保留。"
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setRemove(null)}>
            取消
          </Button>
          <Button
            variant="danger"
            onClick={async () => {
              try {
                await del(`/tasks/${remove}`);
                setRemove(null);
                await refreshTaskViews();
                toast("任务已删除");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            确认删除任务
          </Button>
        </div>
      </Modal>
    </>
  );
}
export function CalendarPage() {
  const [weekly, setWeekly] = useState(false);
  const [calendarView, setCalendarView] = useState("auto");
  const [month, setMonth] = useState(
      () =>
        new Date(
          Number(todayISO().slice(0, 4)),
          Number(todayISO().slice(5, 7)) - 1,
          1,
        ),
    ),
    [selected, setSelected] = useState<string | null>(null);
  async function reschedule(id: number, due_date: string) {
    try {
      await patch("/tasks/" + id, { due_date });
      await refreshTaskViews();
      toast("已调整任务日期");
    } catch (e) {
      errorToast(e);
    }
  }
  const first = new Date(
    month.getFullYear(),
    month.getMonth(),
    weekly ? month.getDate() : 1,
  );
  first.setDate(first.getDate() - ((first.getDay() + 6) % 7));
  const dates = Array.from({ length: weekly ? 7 : 42 }, (_, i) => {
    const date = new Date(first);
    date.setDate(first.getDate() + i);
    return { date, iso: date.toLocaleDateString("sv-SE") };
  });
  const start = dates[0].iso,
    end = dates[dates.length - 1].iso;
  const range = params({ start, end });
  const tasks = useQuery({
    queryKey: ["calendar-tasks", start, end],
    queryFn: async () => {
      const rows = [];
      for (let page = 1; ; page++) {
        const batch = await api(`/tasks?${range}&page_size=500&page=${page}`);
        rows.push(...batch.items);
        if (rows.length >= batch.total || !batch.items.length) return rows;
      }
    },
  });
  const activity = useQuery({
    queryKey: ["calendar-study", start, end],
    queryFn: () => api("/analytics/study-days?" + range),
  });
  const reflections = useQuery({
    queryKey: ["reflections", start, end],
    queryFn: () => api("/study/reflections?" + range),
  });
  const byDate = new Map<string, NonNullable<typeof tasks.data>>();
  for (const task of tasks.data || []) {
    const group = byDate.get(task.due_date) || [];
    group.push(task);
    byDate.set(task.due_date, group);
  }
  const days = dates.map((d) => ({
    ...d,
    tasks: byDate.get(d.iso) || [],
    activity: activity.data?.[d.iso],
  }));
  const agendaDays = days.filter(
    (day) =>
      (weekly || day.date.getMonth() === month.getMonth()) &&
      (day.tasks.length ||
        day.activity?.seconds > 0 ||
        reflections.data?.items?.some(
          (r: { date: string }) => r.date === day.iso,
        )),
  );
  const selectedTasks = (selected && byDate.get(selected)) || [];
  const reflection = reflections.data?.items?.find(
    (r: any) => r.date === selected,
  );
  return (
    <>
      <PageHead
        title="学习日历"
        actions={
          <Button asChild variant="secondary">
            <Link to="/workspace/study">记录今日复盘</Link>
          </Button>
        }
      />
      <div className="calendar-toolbar">
        <h2>
          {weekly
            ? start + " – " + end
            : month.getFullYear() + " 年 " + (month.getMonth() + 1) + " 月"}
        </h2>
        <div className="calendar-navigation">
          <div className="calendar-view-options">
            <select
              aria-label="日历显示方式"
              value={calendarView}
              onChange={(e) => setCalendarView(e.target.value)}
            >
              <option value="auto">自适应视图</option>
              <option value="grid">日历网格</option>
              <option value="agenda">日程列表</option>
            </select>
            <Button
              variant="secondary"
              onClick={() => {
                if (!weekly)
                  setMonth(new Date((selected || todayISO()) + "T12:00:00"));
                setWeekly(!weekly);
              }}
            >
              {weekly ? "月视图" : "周视图"}
            </Button>
          </div>
          <div className="calendar-date-actions">
            <IconButton
              label={weekly ? "上一周" : "上个月"}
              onClick={() =>
                setMonth((m) =>
                  weekly
                    ? new Date(m.getFullYear(), m.getMonth(), m.getDate() - 7)
                    : new Date(m.getFullYear(), m.getMonth() - 1, 1),
                )
              }
            >
              <ChevronLeft size={18} />
            </IconButton>
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                setMonth(
                  new Date(
                    Number(todayISO().slice(0, 4)),
                    Number(todayISO().slice(5, 7)) - 1,
                    Number(todayISO().slice(8)),
                  ),
                )
              }
            >
              {weekly ? "本周" : "本月"}
            </Button>
            <IconButton
              label={weekly ? "下一周" : "下个月"}
              onClick={() =>
                setMonth((m) =>
                  weekly
                    ? new Date(m.getFullYear(), m.getMonth(), m.getDate() + 7)
                    : new Date(m.getFullYear(), m.getMonth() + 1, 1),
                )
              }
            >
              <ChevronRight size={18} />
            </IconButton>
          </div>
        </div>
      </div>
      {(tasks.isError || activity.isError || reflections.isError) && (
        <ErrorState
          error={tasks.error || activity.error || reflections.error}
          retry={() => {
            void tasks.refetch();
            void activity.refetch();
            void reflections.refetch();
          }}
        />
      )}
      <div
        className={`calendar-grid calendar-view-${calendarView}`}
        aria-busy={tasks.isLoading || activity.isLoading}
      >
        {["一", "二", "三", "四", "五", "六", "日"].map((d) => (
          <div key={d} className="calendar-weekday">
            {d}
          </div>
        ))}
        {days.map((d) => (
          <button
            key={d.iso}
            aria-label={`${d.iso} · ${d.tasks.length} 项任务${d.activity?.seconds > 0 ? ` · ${Math.round(d.activity.seconds / 60)} 分钟专注` : ""}`}
            className={cn(
              "calendar-day",
              d.date.getMonth() !== month.getMonth() && "outside",
              d.iso === todayISO() && "today",
            )}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const id = Number(
                e.dataTransfer.getData("application/x-margin-task"),
              );
              if (id && tasks.data?.some((t) => t.id === id))
                void reschedule(id, d.iso);
            }}
            onClick={() => setSelected(d.iso)}
          >
            <span>{d.date.getDate()}</span>
            {d.tasks.slice(0, 2).map((t: any) => (
              <small
                key={t.id}
                draggable
                onDragStart={(e) =>
                  e.dataTransfer.setData(
                    "application/x-margin-task",
                    String(t.id),
                  )
                }
              >
                {t.status === "done" ? "✓ " : ""}
                {t.title}
              </small>
            ))}
            {d.tasks.length > 2 && <small>+{d.tasks.length - 2} 项</small>}
            {d.activity?.seconds > 0 && (
              <small className="calendar-time">
                {Math.round(d.activity.seconds / 60)} 分钟
              </small>
            )}
          </button>
        ))}
      </div>
      <section
        className={`calendar-agenda calendar-view-${calendarView}`}
        aria-label="学习日程"
        aria-busy={tasks.isLoading || activity.isLoading}
      >
        <div className="calendar-agenda-toolbar">
          <h2>{weekly ? "本周日程" : "本月日程"}</h2>
          <input
            type="date"
            aria-label="查看指定日期"
            onChange={(e) => {
              if (e.target.value) setSelected(e.target.value);
            }}
          />
        </div>
        {tasks.isLoading || activity.isLoading ? (
          <Loading />
        ) : agendaDays.length ? (
          agendaDays.map((day) => (
            <button
              type="button"
              className="calendar-agenda-day"
              key={day.iso}
              onClick={() => setSelected(day.iso)}
            >
              <span className="calendar-agenda-date">
                <strong>{day.date.getDate()}</strong>
                <small>
                  {day.date.toLocaleDateString("zh-CN", {
                    month: "short",
                    weekday: "short",
                  })}
                </small>
              </span>
              <span className="calendar-agenda-content">
                {day.tasks.map(
                  (task: { id: number; title: string; status: string }) => (
                    <span key={task.id}>
                      {task.status === "done" ? "✓ " : ""}
                      {task.title}
                    </span>
                  ),
                )}
                {day.activity?.seconds > 0 && (
                  <small>
                    专注 {Math.round(day.activity.seconds / 60)} 分钟
                  </small>
                )}
                {reflections.data?.items?.some(
                  (r: { date: string }) => r.date === day.iso,
                ) && <small>已记录每日复盘</small>}
              </span>
              <ChevronRight size={18} aria-hidden="true" />
            </button>
          ))
        ) : (
          <Empty
            title="这个时间段暂无日程"
            description="任务、专注和每日复盘会在这里汇总，也可选择日期查看。"
          />
        )}
      </section>
      <Modal
        open={!!selected}
        onOpenChange={(v) => !v && setSelected(null)}
        title={selected || "当日记录"}
      >
        {selectedTasks.length ? (
          selectedTasks.map((t: any) => (
            <div className="task-row" key={t.id}>
              <Check size={16} />
              <div>
                <strong>{t.title}</strong>
                <small>
                  {statuses[t.status]} · {t.estimated_minutes} 分钟
                </small>
                <input
                  aria-label={"调整日期 " + t.title}
                  type="date"
                  defaultValue={t.due_date}
                  onBlur={(e) => {
                    if (e.target.value && e.target.value !== t.due_date)
                      void reschedule(t.id, e.target.value);
                  }}
                />
              </div>
            </div>
          ))
        ) : (
          <p className="muted">当天没有计划任务。</p>
        )}
        {reflection && (
          <section style={{ marginTop: 25 }}>
            <h3>每日复盘</h3>
            <Markdown content={reflection.body} />
          </section>
        )}
      </Modal>
    </>
  );
}
