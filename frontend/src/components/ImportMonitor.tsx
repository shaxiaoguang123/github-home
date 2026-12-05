import { operationId } from "../lib/intake";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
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
  id: number;
  kind: string;
  status: string;
  error: string;
  attempt: number;
  model: string;
  provider: string;
  done: number;
  total: number;
  prompt: number;
  updated: string;
  runs: {
    index: number;
    status: string;
    tokens: number | null;
    latency_ms: number | null;
  }[];
};
type Snapshot = {
  scopes: Scope[];
  pages: { page: number; method: string }[];
  jobs: Work[];
};
type Unit = {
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
  }[];
};
type Activity = {
  id: number;
  time: string;
  action: string;
  details: { job?: number; unit?: number; reason?: string; pages?: number };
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
  extract: "拆题与归属",
  import_audit: "独立复核",
  inspect: "原文检查",
  ai: "补充答案",
  format: "格式审查",
};
const verbs: Record<string, string> = {
  "upload.received": "已接收文件",
  "ocr.page": "已保存页面",
  "ocr.done": "原文识别完成",
  "model.queued": "模型任务已排队",
  "model.sent": "请求已发送",
  "model.saved": "已保存模型响应",
  "model.applied": "结果已提交",
  "model.failed": "请求异常",
  "scope.pause": "已暂停派发",
  "scope.resume_safe": "继续安全部分",
  "scope.cancel": "已取消剩余处理",
  "scope.retry_failed": "重试失败项",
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
        stored: number;
        unknown: number[];
        failed: number[];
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
                " 项明确失败的模型任务和识别失败的文件。可能产生费用。"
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
  const q = useQuery({
    queryKey: ["monitor", "unit", jid, job.id, index],
    queryFn: () =>
      api<Unit>(base + "/" + jid + "/units/" + job.id + "/" + index),
    refetchInterval: job.status === "running" ? 2000 : false,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const u = q.data;
  return (
    <div className="trace-unit">
      <strong>第 {index + 1} 段</strong>
      {u.question_id && (
        <Link to={"/workspace/questions/" + u.question_id}> 打开关联题目</Link>
      )}
      {u.context.length > 0 && <p>相邻上文 · {u.context.join("、")}</p>}
      {u.attempts.map((a) => (
        <p key={a.id}>
          {new Date(a.started * 1000).toLocaleString()} ·{" "}
          {states[a.state] || a.state} {a.reason}{" "}
          {a.finished ? Math.round(a.finished - a.started) + " 秒" : " "}
          {a.retry_at
            ? " · 可重试时间 " +
              new Date(a.retry_at * 1000).toLocaleTimeString()
            : ""}
        </p>
      ))}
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
      {u.result != null && (
        <details>
          <summary>查看本段结果</summary>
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
          {verbs[e.action] || e.action} {e.details.job && "#" + e.details.job}{" "}
          {e.details.unit && "· 第 " + e.details.unit + " 段"}{" "}
          {e.details.pages && "· " + e.details.pages + " 页"} {e.details.reason}
        </li>
      ))}
    </ol>
  );
}
export function ImportMonitor({ jid }: { jid: number }) {
  const [open, toggle] = useState(false),
    [selected, select] = useState<number | null>(null),
    [part, pick] = useState<number | null>(null);
  const q = useQuery({
    queryKey: ["monitor", jid],
    queryFn: () => api<Snapshot>(base + "/" + jid + "/stages"),
    refetchInterval: open ? 2200 : 9000,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return null;
  const { jobs, scopes, pages } = q.data;
  const active =
    jobs.find((j) => j.status === "running") ||
    jobs.find((j) => j.status === "queued") ||
    jobs.at(-1);
  const job = selected === null ? active : jobs.find((j) => j.id === selected);
  const index = job ? Math.min(part ?? job.done, job.total - 1) : 0;
  return (
    <section className="panel import-monitor">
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
                  {kinds[j.kind] || j.kind} #{j.id}
                  <small>
                    {states[j.status] || j.status} · {j.done}/{j.total}
                  </small>
                </button>
              ))}
            </nav>
            <div>
              {job ? (
                <>
                  <h3>
                    {kinds[job.kind] || job.kind} · {job.done}/{job.total}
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
                  {job.error && (
                    <p role="status">
                      {job.error === "result_unknown"
                        ? "上次请求可能已计费，需确认后才能重发"
                        : job.error}
                    </p>
                  )}
                  {["failed", "interrupted", "paused"].includes(job.status) && (
                    <Button
                      onClick={async () => {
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
                        : "继续此任务"}
                    </Button>
                  )}
                  <div className="trace-parts">
                    {Array.from({ length: job.total }, (_, i) => (
                      <button
                        key={i}
                        data-state={
                          i < job.done
                            ? "done"
                            : i === job.done
                              ? job.status
                              : "waiting"
                        }
                        aria-pressed={i === index}
                        aria-label={
                          "第 " +
                          (i + 1) +
                          " 段，" +
                          (i < job.done
                            ? "已保存"
                            : i === job.done
                              ? states[job.status]
                              : "等待")
                        }
                        onClick={() => {
                          select(job.id);
                          pick(i);
                        }}
                      >
                        {i + 1}
                      </button>
                    ))}
                  </div>
                  {index >= 0 && (
                    <UnitPanel jid={jid} job={job} index={index} />
                  )}
                </>
              ) : (
                <div className="trace-parts">
                  {pages.map((p) => (
                    <a
                      key={p.page}
                      href={"/api/import/" + jid + "/pages/" + p.page}
                      target="_blank"
                      rel="noreferrer"
                      title={p.method}
                    >
                      {p.page}
                    </a>
                  ))}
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
