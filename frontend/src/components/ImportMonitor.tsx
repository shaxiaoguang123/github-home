import { flagLabels } from "./ReviewQueue";
import { AuditReplayComparison, ReplayAudit, type AuditReplayResult } from "./AuditReplay";
import { operationId } from "../lib/intake";
import { useState, useSyncExternalStore } from "react";
import { Link, useNavigate } from "react-router-dom";
import { onlineManager, useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { api, post, refresh } from "../lib/api";
import { resumeModel } from "../lib/modelDispatch";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState, Loading } from "./ui";
import "./ImportMonitor.css";

export type Scope = {
  key: string;
  state: string;
  revision: number;
  limit: number;
};
type Work = {
  send_tables: boolean;
  format_field: "stem" | "answer" | null;
  manual_audit: string | null;
  audit_replay?: boolean;
  classification_unit?: number | null;
  id: number;
  kind: string;
  joining: boolean;
  wait: string;
  request_seconds: number | null;
  requests: number;
  parent: number | null;
  status: string;
  error: string;
  attempt: number;
  model: string;
  provider: string;
  done: number;
  total: number;
  prompt: number;
  updated: string;
  review_units: { index: number; reason: string; blocks: number }[];
  runs: {
    index: number;
    status: string;
    tokens: number | null;
    latency_ms: number | null;
  }[];
};
type Snapshot = {
  scopes: Scope[];
  pages: {
    page: number;
    method: string;
    failed?: boolean;
    preview: boolean;
    text: string;
  }[];
  jobs: Work[];
};
type Unit = {
  audit_replays?: { id: number; status: string }[];
  audit_replay_result?: AuditReplayResult;
  source_notes?: { id: string; title: string; note: string }[];
  classification?: {
    id: string;
    title: string;
    previous: string;
    proposed: string;
    reason: string;
    status: "pending" | "review" | "suggested" | "superseded";
  }[] | null;
  review: { reason: string; blocks: number | null } | null;
  questions?: {
    ignored: number;
    unassigned: number;
    items: {
      id: string;
      title: string;
      stem: string;
      answer: string;
      category: string;
      tags: string[];
      reason: string;
    }[];
  } | null;
  replay?: {
    separate: boolean;
    expected: string;
    destination: string;
    model: string;
    blocks: number;
    context: number;
    first: number;
    last: number;
    locked: number;
    drafts: number;
    followup: { expected: string; destination: string; model: string } | null;
  } | null;
  split: {
    expected: string;
    destination: string;
    model: string;
    prompt: number;
    kept: number;
    parts: {
      blocks: number;
      first: string;
      last: string;
      pages: number[];
      context: string[];
    }[];
  } | null;
  split_needed: boolean;
  blocks: [string, string][];
  version: string;
  result: unknown;
  context: string[];
  question_id?: number;
  attempts: {
    id: number;
    started: number;
    finished: number | null;
    state: string;
    reason: string;
    retry_at: number | null;
    before_split: boolean;
  }[];
};
type Activity = {
  id: number;
  time: string;
  action: string;
  details: {
    job?: number;
    unit?: number;
    reason?: string;
    pages?: number;
    page?: number;
    failed?: number;
  };
};
const base = "/v3/imports";
const states: Record<string, string> = {
  queued: "等待派发",
  running: "执行中",
  completed: "已完成",
  paused: "已暂停",
  failed: "失败",
  interrupted: "已中断",
  cancelled: "已取消",
  sent: "已发送",
  saved: "已保存响应",
  applied: "已提交",
  unknown: "结果未知",
  discarded: "已丢弃过期结果",
  invalid: "校验失败",
  resend_authorized: "已授权重发",
};
const kinds: Record<string, string> = {
  extract_part: "独立拆题",
  import_audit_part: "分组复核",
  extract: "拆题与归属",
  import_audit: "独立复核",
  inspect: "原文检查",
  ai: "补充答案",
  format: "格式审查",
  classify: "单题分类复查",
};
const verbs: Record<string, string> = {
  "format.passed": "排版核对通过",
  "format.review": "排版需核对",
  "parts.created": "已划分独立分组",
  "parts.published": "分组已交付",
  "parts.held": "受原文归属调整影响的分片保留待校对",
  "audit.superseded": "草稿或来源已更新，旧复核结果留档",
  "audit.candidate_queued": "单题独立复核已排队",
  "audit.group_queued": "分片复核已排队",
  "audit.candidate_adopted": "已采用单题复核意见",
  "audit.source_queued": "已入库题的来源复核已排队",
  "parts.joined": "已按原文顺序合并",
  "unit.replay": "已单独重跑原文片段",
  "format.published_queued": "已提交入库后排版复查",
  "format.published_adopted": "已采用复查排版",
  "replay.audit_unavailable": "独立复核未启动，重拆草稿已保留",
  "unit.split": "已缩小本段处理范围",
  "unit.deferred": "保留原文转人工",
  "unit.needs_review": "拆题结果未通过校验，原文待处理",
  "upload.received": "已接收文件",
  "ocr.page": "已保存页面",
  "ocr.page_failed": "页面识别失败",
  "ocr.done": "原文识别完成",
  "ocr.replay_queued": "指定页面已排队重识别",
  "ocr.replay_analyzing": "新版原文已进入拆题",
  "ocr.replay_waiting": "新版原文已保存，等待确认发送",
  "model.queued": "模型任务已排队",
  "model.sent": "请求已发送",
  "model.saved": "已保存模型响应",
  "model.applied": "结果已提交",
  "model.failed": "请求异常",
  "scope.pause": "已暂停派发",
  "scope.resume_safe": "继续安全部分",
  "scope.cancel": "已取消剩余处理",
  "scope.retry_failed": "重试失败项",
  "answer.recovery_queued": "仅补缺失参考答案已排队",
  "answer.superseded": "题目已改变或已有参考答案，保留本次回执",
  "scope.limit": "调整并发",
};
const sync = () =>
  refresh(
    "import",
    "imports",
    "import-batch",
    "import-review",
    "monitor",
    "model-runtime",
    "import-task",
  );
export function ScopeControls({ scope: s }: { scope: Scope }) {
  const [busy, set] = useState(false);
  const name = s.key.startsWith("batch:") ? "整批" : "文件";
  async function act(action: string) {
    set(true);
    try {
      const pre = await api<{
        revision: number;
        preview_hash: string;
        saved_pages: number;
        retry_pages: number;
        protected_pages: number;
        stored: number;
        unknown: number[];
        failed: number[];
        resize: number[];
        paused_jobs: number;
        active: number;
      }>(base + "/control/preview?key=" + encodeURIComponent(s.key));
      if (pre.revision !== s.revision)
        throw Error("其他页面已修改状态，请刷新");
      let limit = s.limit;
      if (action === "limit") {
        const v = prompt(
          name + "并发上限（0 表示仅使用供应商限制，最大 64）",
          String(limit),
        );
        if (v === null) return;
        if (!/^\d+$/.test(v) || Number(v) > 64)
          throw Error("请输入 0 至 64 的整数");
        limit = Number(v);
      } else if (action !== "pause") {
        const msg =
          action === "cancel"
            ? "停止剩余工作，保留已入库内容。已发送请求可能仍收费。"
            : action === "retry_failed"
              ? "重试 " +
                pre.failed.length +
                " 项模型任务、" +
                pre.retry_pages +
                " 个失败页及整份解析失败的资料。可能产生费用。" +
                (pre.protected_pages
                  ? " 有校对记录的 " +
                    pre.protected_pages +
                    " 页请从文件详情另建识别任务。"
                  : "") +
                (pre.resize.length
                  ? " 另有 " +
                    pre.resize.length +
                    " 项超限或截断任务，请到分片详情处理。"
                  : "")
              : "继续未完成的安全工作。单独暂停的子任务保持暂停。";
        if (
          !confirm(
            msg +
              "\n已保存 " +
              pre.saved_pages +
              " 页，已入库 " +
              pre.stored +
              " 条，结果未知 " +
              pre.unknown.length +
              " 项。未知请求不会自动重发。",
          )
        )
          return;
      }
      await post(base + "/control", {
        key: s.key,
        expected_revision: s.revision,
        preview_hash: pre.preview_hash,
        action,
        limit,
        idempotency_key: operationId(),
      });
      toast(
        action === "pause"
          ? "已停止新派发，在途请求结束后保存"
          : "已更新" + name + "处理设置",
      );
    } catch (e) {
      errorToast(e);
    } finally {
      set(false);
      void sync();
    }
  }
  return (
    <div className="v3-controls" aria-label={name + "控制"}>
      <Button
        size="sm"
        variant="secondary"
        disabled={busy}
        onClick={() => void act(s.state === "active" ? "pause" : "resume_safe")}
      >
        {s.state === "active" ? "暂停" + name : "继续" + name + "安全部分"}
      </Button>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        onClick={() => void act("limit")}
      >
        {name}并发 · {s.limit || "共享"}
      </Button>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        onClick={() => void act("retry_failed")}
      >
        仅重试失败项
      </Button>
      {s.state !== "cancelled" && (
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          onClick={() => void act("cancel")}
        >
          停止{name}剩余处理
        </Button>
      )}
    </div>
  );
}
function UnitPanel({
  jid,
  job,
  index,
}: {
  jid: number;
  job: Work;
  index: number;
}) {
  const navigate = useNavigate();
  const [splitting, setSplitting] = useState(false);
  const [replaying, setReplaying] = useState(false);
  const q = useQuery({
    queryKey: [
      "monitor",
      "unit",
      jid,
      job.id,
      index,
      job.done,
      job.attempt,
      job.status,
      job.review_units?.find((unit) => unit.index === index)?.blocks,
    ],
    queryFn: () =>
      api<Unit>(base + "/" + jid + "/units/" + job.id + "/" + index),
    refetchInterval: job.status === "running" ? 2000 : false,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const u = q.data;
  const scope = u.split;
  async function split() {
    if (
      !scope ||
      !confirm(
        "确认将下列两段原文及必要上下文分别发送到 " +
          scope.destination +
          " / " +
          scope.model +
          "？本次可能产生模型用量。",
      )
    )
      return;
    setSplitting(true);
    try {
      await post(
        base + "/" + jid + "/units/" + job.id + "/" + index + "/split",
        {
          expected: scope.expected,
        },
      );
      toast("已将失败分片拆成两段排队");
      await sync();
    } catch (e) {
      errorToast(e);
    } finally {
      setSplitting(false);
    }
  }
  async function replay(followup: boolean) {
    const plan = u.replay;
    const approval = followup ? plan?.followup : plan;
    if (!plan || !approval) return;
    const from = plan.first + 1;
    const to = plan.last + 1;
    const range = from === to ? String(from) : from + " 至 " + to;
    const review = plan.followup;
    if (
      !confirm(
        `复用第 ${range} 段已识别的原文。将 ${plan.blocks} 个原文块、${plan.context} 个相邻上下文块和分类信息发送至 ${plan.destination} / ${plan.model}，预计 ${to - from + 1} 次拆题调用。` +
          (followup && review
            ? `\n候选及上述范围内的相关原文会发送至 ${review.destination} / ${review.model} 独立复核。需要模型排版时，只将该候选的 Markdown 发送至拆题模型。`
            : "") +
          (plan.separate || followup
            ? `\n结果进入独立校对副本。原文件中受此范围影响的 ${plan.drafts} 份候选和 ${plan.locked} 道关联题目会保留。由你确认入库。`
            : "\n结果进入当前校对区。") +
          "\n本次可能计费，确认继续？",
      )
    )
      return;
    setReplaying(true);
    try {
      const result = await post<{ import_id: number }>(
        base + "/" + jid + "/units/" + job.id + "/" + index + "/replay",
        { expected: approval.expected, followup },
      );
      if (result.import_id !== jid)
        navigate("/workspace/import/" + result.import_id);
      toast(followup ? "已排队重拆并复核" : "已排队重新分析确认的原文范围");
      await sync();
    } catch (e) {
      errorToast(e);
    } finally {
      setReplaying(false);
    }
  }
  return (
    <div className="trace-unit">
      <strong>{u.classification ? "分类复查" : "第 " + (index + 1) + " 段"}</strong>
      {u.review && (
        <p role="status">
          {problems[u.review.reason] || u.review.reason} ·{" "}
          {u.review.blocks === null
            ? "历史原文版本"
            : u.review.blocks
              ? u.review.blocks + " 块原文待处理"
              : "本段原文已归属"}
        </p>
      )}
      {u.question_id && (
        <Link to={"/workspace/questions/" + u.question_id}> 打开关联题目</Link>
      )}
      {u.context.length > 0 && <p>相邻上文 · {u.context.join("、")}</p>}
      {u.attempts.map((a) => (
        <p key={a.id}>
          {new Date(a.started * 1000).toLocaleString()} ·{" "}
          {a.before_split && "拆分前 · "}
          {states[a.state] || a.state} {problems[a.reason] || a.reason}{" "}
          {a.finished ? Math.round(a.finished - a.started) + " 秒" : " "}
          {a.retry_at
            ? " · 可重试时间 " +
              new Date(a.retry_at * 1000).toLocaleTimeString()
            : ""}
        </p>
      ))}
      {u.classification && (
        <section className="trace-recovery trace-classification" aria-label="分类复查范围">
          {u.classification.map((item) => (
            <article key={item.id} className="trace-audit-question">
              <h4>{item.title}</h4>
              {item.previous && <p>初判 · {item.previous}</p>}
              <p>
                {{
                  pending: "等待复查意见",
                  review: "分类仍待核对",
                  suggested: "复查建议",
                  superseded: "校对稿已更新，复查意见留档",
                }[item.status]}
                {item.proposed && " · " + item.proposed}
              </p>
              {item.reason && <p>{item.reason}</p>}
            </article>
          ))}
        </section>
      )}
      {scope ? (
        <section className="trace-recovery" aria-label="缩小原文范围">
          <h4>从较小片段继续</h4>
          <p>
            当前失败段拆成两段，预计各调用一次。
            {scope.kept > 0 && "复用已保存的 " + scope.kept + " 段结果。"}
          </p>
          <p>
            {scope.destination} / {scope.model} · 提示词 v{scope.prompt}
          </p>
          <ol>
            {scope.parts.map((part) => (
              <li key={part.first}>
                第 {part.pages.join("、")} 页 · {part.blocks} 块 · {part.first}{" "}
                至 {part.last}
                {part.context.length > 0 &&
                  " · 上文 " + part.context.join("、")}
              </li>
            ))}
          </ol>
          <Button disabled={splitting} onClick={() => void split()}>
            {splitting ? "正在排队" : "拆成两段继续"}
          </Button>
        </section>
      ) : (
        u.split_needed && (
          <p>
            当前分片无法按已确认的题目边界拆开。可转人工保留原文，或调整模型与处理范围后重新分析。
          </p>
        )
      )}
      {u.questions && !u.review && (
        <section aria-label="本段拆题结果">
          <h4>本段提取 · {u.questions.items.length} 项</h4>
          <p>
            未归属 {u.questions.unassigned} 块 · 建议忽略 {u.questions.ignored}{" "}
            块。以下为拆题时的候选，最终版本见校对区或题库。
          </p>
          {u.questions.items.map((item) => (
            <details key={item.id}>
              <summary>{item.title}</summary>
              <p>
                建议分类 · {item.category || "待判断"}
                {item.tags.length > 0 && " · " + item.tags.join("、")}
              </p>
              {item.reason && <p>{item.reason}</p>}
              {item.stem && (
                <>
                  <strong>题干原文</strong>
                  <pre>{item.stem}</pre>
                </>
              )}
              <strong>来源答案</strong>
              <pre>{item.answer || "本段没有来源答案"}</pre>
              <Link
                to={
                  "/workspace/import/" +
                  jid +
                  "?version=" +
                  encodeURIComponent(u.version) +
                  "&block=" +
                  encodeURIComponent(item.id)
                }
              >
                定位题目原文
              </Link>
            </details>
          ))}
        </section>
      )}
      {u.blocks.length > 0 && (
        <details>
          <summary>原文范围 · {u.blocks.length} 块</summary>
          {u.blocks.map(([id, text]) => (
            <p key={id}>
              <Link
                to={
                  "/workspace/import/" +
                  jid +
                  "?version=" +
                  encodeURIComponent(u.version) +
                  "&block=" +
                  encodeURIComponent(id)
                }
              >
                {id}
              </Link>{" "}
              {text}
            </p>
          ))}
        </details>
      )}
      {u.replay && (
        <section className="trace-recovery" aria-label="重跑原文分片">
          {u.replay.first !== u.replay.last && (
            <p>
              题干与答案涉及第 {u.replay.first + 1} 至 {u.replay.last + 1}{" "}
              段，重拆时会一起核对。
            </p>
          )}
          {u.replay.followup && (
            <p>
              局部重拆后可继续独立复核并按需整理 Markdown，在副本里确认入库。
            </p>
          )}
          <div className="trace-actions" aria-busy={replaying}>
            {u.replay.followup && (
              <Button disabled={replaying} onClick={() => void replay(true)}>
                重拆并复核
              </Button>
            )}
            <Button
              variant="secondary"
              disabled={replaying}
              onClick={() => void replay(false)}
            >
              {u.replay.first !== u.replay.last
                ? "核对关联分片并重拆"
                : u.replay.separate
                  ? "另建副本重拆此段"
                  : "仅重拆此段"}
            </Button>
            {replaying && <span role="status">正在排队</span>}
          </div>
        </section>
      )}
      {u.audit_replays && (
        <ReplayAudit jid={jid} job={job.id} index={index} history={u.audit_replays} states={states} />
      )}
      {u.audit_replay_result && <AuditReplayComparison jid={jid} result={u.audit_replay_result} />}
      {!!u.source_notes?.length && (
        <section className="trace-recovery" aria-label="来源答案的模型意见">
          <h4>来源答案的模型意见</h4>
          <p>表格和答案范围已按作者标注核对，原答案照录。</p>
          {u.source_notes.map((item) => (
            <article key={item.id} className="trace-audit-question">
              <h4>{item.title}</h4>
              <p>{item.note}</p>
            </article>
          ))}
        </section>
      )}
      {u.result != null && (
        <details>
          <summary>查看本段结构化结果</summary>
          <pre>{JSON.stringify(u.result, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}
function Events({ jid }: { jid: number }) {
  const q = useQuery<{ items: Activity[]; after: number }>({
    queryKey: ["monitor", "events", jid],
    queryFn: async ({ client, queryKey }) => {
      const old = client.getQueryData<{ items: Activity[]; after: number }>(
        queryKey,
      );
      let after = old?.after || 0;
      const items = [...(old?.items || [])];
      for (let i = 0; i < 10; i++) {
        const page = await api<{ items: Activity[]; more: boolean }>(
          base + "/" + jid + "/events?after=" + after,
        );
        items.push(...page.items);
        after = items.at(-1)?.id || after;
        if (!page.more) break;
      }
      return { items: items.slice(-300), after };
    },
    refetchInterval: 3500,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  return (
    <ol className="trace-events">
      {[...(q.data?.items || [])].reverse().map((e) => (
        <li key={e.id}>
          <time>{new Date(e.time).toLocaleTimeString()}</time>{" "}
          {e.action === "ocr.done" && e.details.failed
            ? "页面识别结束"
            : verbs[e.action] || e.action}{" "}
          {e.details.job && "#" + e.details.job}{" "}
          {e.details.unit && "· 第 " + e.details.unit + " 段"}{" "}
          {e.details.page && "· 第 " + e.details.page + " 页"}{" "}
          {e.details.pages && "· " + e.details.pages + " 页"}{" "}
          {e.action === "ocr.done" &&
            !!e.details.failed &&
            "· " + e.details.failed + " 页失败"}{" "}
          {e.details.reason && (problems[e.details.reason] || e.details.reason)}
        </li>
      ))}
    </ol>
  );
}
export function transientFailure(error: unknown) {
  return (
    error instanceof TypeError ||
    (typeof error === "object" &&
      error !== null &&
      "status" in error &&
      Number(error.status) >= 500)
  );
}
const subscribeOnline = (notify: () => void) => onlineManager.subscribe(notify);
export function ImportMonitor({ jid }: { jid: number }) {
  const online = useSyncExternalStore(subscribeOnline, () =>
    onlineManager.isOnline(),
  );
  const params = new URLSearchParams(location.search);
  const task = Number(params.get("task")) || null;
  const unit = Number(params.get("unit"));
  const [open, toggle] = useState(!!task),
    [selected, select] = useState<number | null>(task),
    [part, pick] = useState<number | null>(
      task && Number.isSafeInteger(unit) && unit > 0 ? unit - 1 : null,
    );
  const q = useQuery({
    queryKey: ["monitor", jid],
    queryFn: () => api<Snapshot>(base + "/" + jid + "/stages"),
    refetchInterval: open ? 2200 : 9000,
  });
  if (q.isError && (!q.data || !transientFailure(q.error)))
    return <ErrorState error={q.error} />;
  if (!q.data) return null;
  const { jobs, scopes, pages } = q.data;
  const held =
    jobs.find((j) => !j.parent && j.review_units?.length) ||
    jobs.find((j) => j.review_units?.length);
  const firstHeld = held?.review_units[0];
  const active =
    jobs.find((j) => j.status === "running") ||
    jobs.find((j) => j.status === "queued" && !j.joining) ||
    held ||
    jobs.at(-1);
  const job = selected === null ? active : jobs.find((j) => j.id === selected);
  const index = job
    ? Math.min(
        part ??
          (job.status === "completed"
            ? job.review_units?.[0]?.index
            : undefined) ??
          job.done,
        job.total - 1,
      )
    : 0;
  return (
    <section className="panel import-monitor">
      {(!online || q.isError || q.isPaused) && (
        <p role="status">
          暂时无法同步，以下为 {new Date(q.dataUpdatedAt).toLocaleTimeString()}{" "}
          的进度。后台可能仍在运行，连接恢复后会自动更新。
          {online && (
            <Button variant="ghost" onClick={() => void q.refetch()}>
              重新连接
            </Button>
          )}
        </p>
      )}
      {scopes
        .filter((s) => s.state !== "active")
        .map((s) => (
          <p key={s.key}>
            {s.key.startsWith("batch:") ? "本批" : "文件"}
            {s.state === "paused"
              ? "已暂停派发，已发请求返回后保存"
              : "已停止剩余处理"}
          </p>
        ))}
      {scopes.slice(0, 1).map((s) => (
        <ScopeControls key={s.key} scope={s} />
      ))}
      {scopes
        .slice(1)
        .filter((s) => s.state !== "active")
        .map((s) => (
          <ScopeControls key={s.key} scope={s} />
        ))}
      {held && firstHeld && (
        <div className="trace-attention">
          <span role="status">
            第 {firstHeld.index + 1} 段 · {firstHeld.blocks} 块原文待处理
          </span>
          <Button
            variant="secondary"
            onClick={() => {
              toggle(true);
              select(held.id);
              pick(firstHeld.index);
            }}
          >
            查看待处理分片
          </Button>
        </div>
      )}
      <Button
        variant="ghost"
        aria-expanded={open}
        onClick={() => toggle(!open)}
      >
        {open ? "收起" : "展开"}分片与执行记录 · {jobs.length} 个任务
      </Button>
      {open && (
        <>
          <div className="trace-grid">
            <nav aria-label="处理阶段">
              <button
                aria-pressed={selected === null}
                onClick={() => {
                  select(null);
                  pick(null);
                }}
              >
                跟随当前步骤
              </button>
              <button aria-pressed={selected === 0} onClick={() => select(0)}>
                原文识别 · {pages.length} 页
              </button>
              {jobs.map((j) => (
                <button
                  key={j.id}
                  aria-pressed={job?.id === j.id}
                  onClick={() => {
                    select(j.id);
                    pick(null);
                  }}
                >
                  {j.audit_replay
                    ? "分片复核重跑"
                    : j.manual_audit
                      ? "单题独立复核"
                      : kinds[j.kind] || j.kind}{" "}
                  #{j.id}
                  <small>
                    {j.joining
                      ? "等待合并"
                      : j.status === "completed" && j.review_units?.length
                        ? "执行结束"
                        : states[j.status] || j.status}{" "}
                    · {j.done}/{j.total}
                    {!!j.review_units?.length &&
                      " · " + j.review_units.length + " 段待处理"}
                  </small>
                </button>
              ))}
            </nav>
            <div>
              {job ? (
                <>
                  <h3>
                    {job.audit_replay
                      ? "分片复核重跑"
                      : job.manual_audit
                        ? "单题独立复核"
                        : kinds[job.kind] || job.kind}
                    {job.format_field &&
                      (job.format_field === "stem" ? " · 题干" : " · 来源答案")}
                    {job.send_tables && "（含本题表格裁图）"} · {job.done}/
                    {job.total}
                  </h3>
                  <p>
                    {job.provider} / {job.model} · 提示词 v{job.prompt}
                  </p>
                  <p>
                    已记录 {job.runs.length} 次调用 ·{" "}
                    {job.runs.some((r) => r.tokens != null)
                      ? job.runs.reduce((n, r) => n + (r.tokens || 0), 0) +
                        " 已报告 Token"
                      : "用量未返回"}
                  </p>
                  {job.request_seconds != null && (
                    <p>
                      本任务直接调用 {job.requests} 次，累计请求耗时{" "}
                      {job.request_seconds} 秒
                    </p>
                  )}
                  {job.wait && <p role="status">{job.wait}</p>}
                  {job.status === "running" && (
                    <small>
                      最近状态或心跳 · {new Date(job.updated).toLocaleString()}
                    </small>
                  )}
                  {job.error && (
                    <p role="status">
                      {job.error === "result_unknown"
                        ? "上次请求可能已计费，需确认后才能重发"
                        : problems[job.error] || job.error}
                    </p>
                  )}
                  <div className="trace-actions">
                    {["failed", "interrupted", "paused"].includes(
                      job.status,
                    ) && (
                      <Button
                        variant={
                          ["context_limit", "output_truncated"].includes(
                            job.error,
                          )
                            ? "secondary"
                            : "default"
                        }
                        onClick={async () => {
                          if (
                            ["context_limit", "output_truncated"].includes(
                              job.error,
                            ) &&
                            !confirm(
                              "继续此任务会按现有范围检查或重发，模型可能再次截断。可在分片详情先缩小范围。确认继续？",
                            )
                          )
                            return;
                          try {
                            await resumeModel(job.id, job.attempt, job.error);
                            await sync();
                          } catch (e) {
                            errorToast(e);
                          }
                        }}
                      >
                        {job.error === "result_unknown"
                          ? "核对后重发"
                          : job.error === "profile_changed"
                            ? "核对发送范围"
                            : ["context_limit", "output_truncated"].includes(
                                  job.error,
                                )
                              ? "按原范围重试"
                              : "继续此任务"}
                      </Button>
                    )}
                    {[
                      "extract_part",
                      "import_audit_part",
                      "extract",
                      "import_audit",
                    ].includes(job.kind) &&
                      job.done !== job.classification_unit &&
                      !job.joining &&
                      ["failed", "interrupted", "paused", "cancelled"].includes(
                        job.status,
                      ) && (
                        <Button
                          variant="secondary"
                          onClick={async () => {
                            const reason = prompt(
                              "这一段将保留原文交给人工核对，其余分片继续。请填写原因",
                            );
                            if (!reason?.trim()) return;
                            try {
                              await post(
                                base +
                                  "/" +
                                  jid +
                                  "/units/" +
                                  job.id +
                                  "/defer",
                                {
                                  attempt: job.attempt,
                                  index: job.done,
                                  reason,
                                },
                              );
                              await sync();
                            } catch (e) {
                              errorToast(e);
                            }
                          }}
                        >
                          此段转人工
                        </Button>
                      )}
                  </div>
                  {job.joining ? (
                    <>
                      <p>按原文顺序汇总。点击分组查看实际进度。</p>
                      <div className="trace-parts">
                        {jobs
                          .filter((c) => c.parent === job.id)
                          .map((c, i) => (
                            <button
                              key={c.id}
                              data-state={
                                c.status === "completed" ? "done" : c.status
                              }
                              onClick={() => {
                                select(c.id);
                                pick(null);
                              }}
                            >
                              {i + 1} · {states[c.status]}
                            </button>
                          ))}
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="trace-parts">
                        {Array.from({ length: job.total }, (_, i) => {
                          const review = job.review_units?.find(
                            (unit) => unit.index === i,
                          );
                          const state = review
                            ? "review"
                            : i < job.done
                              ? "done"
                              : i === job.done
                                ? job.status
                                : "waiting";
                          const label = review
                            ? review.blocks + " 块原文待处理"
                            : state === "done"
                              ? "已保存"
                              : states[state] || "等待";
                          const name = i === job.classification_unit ? "分类复查" : null;
                          return (
                            <button
                              key={i}
                              className={name ? "trace-classification-step" : undefined}
                              data-state={state}
                              aria-pressed={i === index}
                              aria-label={(name || "第 " + (i + 1) + " 段") + "，" + label}
                              onClick={() => {
                                select(job.id);
                                pick(i);
                              }}
                            >
                              {review && <CircleAlert size={14} aria-hidden />}
                              {name || i + 1}
                            </button>
                          );
                        })}
                      </div>
                      {index >= 0 && (
                        <UnitPanel
                          key={`${job.id}:${index}`}
                          jid={jid}
                          job={job}
                          index={index}
                        />
                      )}
                    </>
                  )}
                </>
              ) : (
                <div className="trace-parts">
                  {pages.map((p) =>
                    p.failed ? (
                      <Link
                        key={p.page}
                        to={`/workspace/import/${jid}?ocrPage=${p.page}`}
                        data-state="failed"
                        aria-label={`第 ${p.page} 页识别失败`}
                      >
                        <CircleAlert size={14} aria-hidden />
                        {p.page}
                      </Link>
                    ) : p.preview ? (
                      <a
                        key={p.page}
                        href={"/api/import/" + jid + "/pages/" + p.page}
                        target="_blank"
                        rel="noreferrer"
                        title={p.method}
                      >
                        {p.page}
                      </a>
                    ) : (
                      <details key={p.page} style={{ gridColumn: "1/-1" }}>
                        <summary>
                          第 {p.page} 页 · {p.method}
                        </summary>
                        {p.text}
                      </details>
                    ),
                  )}
                </div>
              )}
            </div>
          </div>
          <h3>最近事件</h3>
          <Events jid={jid} />
        </>
      )}
    </section>
  );
}

const problems: Record<string, string> = {
  ...flagLabels,
  checkpoint_mismatch: "保存的响应校验失败，已停止写入，请核对备份",
  source_changed: "原文或候选已变化，已保留响应，未重新发送",
  result_unknown: "请求可能已计费，请核对后决定是否重发",
  rate_limited: "服务限流",
  quota_exhausted: "供应商余额或额度不足",
  http_401: "请检查密钥",
  http_403: "服务拒绝访问",
  context_limit: "单段超过模型上下文",
  output_truncated: "模型输出被截断，本段未提交",
  output_filtered: "模型拒绝或过滤了响应，本段未提交",
  output_incomplete: "模型未完成响应，本段未提交",
  profile_changed: "发送配置已变化",
  format_review: "Markdown 需要核对",
  candidate_review: "候选题待确认",
  duplicate_candidate: "疑似重复题目",
  unassigned: "有未归属的原文",
  parse_failed: "文档解析失败",
  recognition_failed: "页面识别失败",
  local_commit_failed: "本地保存失败，可复用响应",
  invalid_result: "返回结果未通过校验",
  source_deferred: "原文已转人工",
};
export { states as importJobStates, problems as importProblems };
export function ImportIssues() {
  const q = useQuery({
    queryKey: ["monitor", "issues"],
    queryFn: () =>
      api<
        {
          code: string;
          count: number;
          items: {
            file: number;
            job?: number;
            unit?: number;
            provider?: string;
            candidate?: string;
            title?: string;
            reasons?: string[];
            pages?: number[];
            page?: number;
            blocks?: number;
          }[];
        }[]
      >(base + "/issues"),
    refetchInterval: 10000,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data?.length) return null;
  return (
    <details className="intake-issues">
      <summary>
        需要处理 · {q.data.reduce((n, g) => n + g.count, 0)} 项，按原因查看
      </summary>
      {q.data.map((g) => (
        <details key={g.code}>
          <summary>
            {problems[g.code] || g.code} · {g.count}
          </summary>
          {g.items.map((r, i) => (
            <p key={i}>
              <Link
                to={
                  "/workspace/import/" +
                  r.file +
                  (r.job
                    ? "?task=" + r.job + (r.unit ? "&unit=" + r.unit : "")
                    : r.candidate
                      ? "?candidate=" + encodeURIComponent(r.candidate)
                      : r.page
                        ? "?ocrPage=" + r.page
                        : "")
                }
              >
                文件 #{r.file} {r.provider}{" "}
                {r.job && "任务 #" + r.job + " · 第 " + r.unit + " 段"}{" "}
                {r.page && "第 " + r.page + " 页"} {r.title || r.candidate}{" "}
                {r.blocks && r.blocks + " 个原文块"} →
              </Link>
              {!!r.reasons?.length && (
                <small>
                  {" "}
                  ·{" "}
                  {r.reasons
                    .map((reason) => problems[reason] || reason)
                    .join("、")}
                  {!!r.pages?.length && " · 第 " + r.pages.join("、") + " 页"}
                </small>
              )}
            </p>
          ))}
          {g.count > g.items.length && (
            <small>仅显示前 {g.items.length} 项，处理后会更新。</small>
          )}
        </details>
      ))}
    </details>
  );
}
