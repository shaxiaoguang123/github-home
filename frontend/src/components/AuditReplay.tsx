import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, post, refresh } from "../lib/api";
import { operationId } from "../lib/intake";
import { errorToast } from "../lib/store";
import { Button, ErrorState, Loading, Modal } from "./ui";

type Question = {
  id: string;
  title: string;
  kind: "draft" | "stored";
  question?: number;
  pages: number[];
  versions?: {
    question_version: number;
    answer_version: number | null;
    has_original_answer: boolean;
  };
};

type Verdict = {
  id: string;
  decision: "accept" | "review";
  reason: string;
  omit_tags?: string[];
};

export type AuditReplayResult = {
  previous_job: number;
  previous_unit: number;
  previous: Verdict[];
  verdicts: Verdict[];
  stale: string[];
  questions: Question[];
};

type AuditReplayPlan = {
  plan: {
    expected: string;
    destination: string;
    model: string;
    blocks: number;
    questions: Question[];
  } | null;
  skipped: { id: string; title?: string; reason: string }[];
};

const skipReasons: Record<string, string> = {
  format_waiting: "Markdown 正在审查",
  scope_changed: "当前来源范围已变化",
  source_missing: "原题或来源已移除",
  source_ambiguous: "存在多个匹配来源",
  source_too_long: "超过本次可复核长度",
};

function fileTask(jid: number, job: number, index = 0) {
  return "/workspace/import/" + jid + "?task=" + job + "&unit=" + (index + 1);
}

export function ReplayAudit({
  jid,
  job,
  index,
  history,
  states,
}: {
  jid: number;
  job: number;
  index: number;
  history: { id: number; status: string }[];
  states: Record<string, string>;
}) {
  const [operation, setOperation] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const path =
    "/v3/imports/" + jid + "/units/" + job + "/" + index + "/audit-replay";
  const preview = useQuery({
    queryKey: ["monitor", "audit-replay", jid, job, index, operation],
    queryFn: () => api<AuditReplayPlan>(path),
    enabled: !!operation,
  });
  const plan = preview.data?.plan;
  const active = history.some((j) =>
    ["queued", "running", "paused", "interrupted"].includes(j.status),
  );

  async function start() {
    if (!plan) return;
    setBusy(true);
    try {
      const result = await post<{ job_id: number }>(path, {
        expected: plan.expected,
        operation,
      });
      setOperation("");
      await refresh("monitor", "import", "import-task");
      navigate(fileTask(jid, result.job_id));
    } catch (error) {
      errorToast(error);
      void preview.refetch();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="trace-recovery" aria-label="独立复核重跑">
      {!active && (
        <Button
          variant="secondary"
          onClick={(event) => {
            event.currentTarget.focus({ preventScroll: true });
            setOperation(operationId());
          }}
        >
          仅重跑此段复核
        </Button>
      )}
      {active && <p role="status">本段已有待处理的重跑任务。</p>}
      {!!history.length && (
        <ul>
          {history.map((h) => (
            <li key={h.id}>
              <Link className="text-link" to={fileTask(jid, h.id)}>
                重跑 #{h.id} · {states[h.status] || h.status}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Modal
        open={!!operation}
        onOpenChange={(open) => {
          if (!open && !busy) setOperation("");
        }}
        title="重跑独立复核"
        description="意见保存在本次记录，供你对照核对。"
      >
        {preview.isError ? (
          <ErrorState
            error={preview.error}
            retry={() => void preview.refetch()}
          />
        ) : !preview.data ? (
          <Loading />
        ) : (
          <div className="trace-audit-plan">
            {plan ? (
              <>
                <p>
                  将发送 {plan.questions.length} 道题的当前题面、对应参考答案和{" "}
                  {plan.blocks} 个原文块。模型服务可能计费。
                </p>
                <dl className="trace-audit-target">
                  <dt>复核模型</dt>
                  <dd>{plan.model}</dd>
                  <dt>服务地址</dt>
                  <dd>{plan.destination}</dd>
                </dl>
                <ul aria-label="本次复核的题目">
                  {plan.questions.map((q) => (
                    <li key={q.id}>
                      <strong>{q.title}</strong>
                      <small>
                        {q.kind === "stored" ? "已入库" : "校对稿"}
                        {!!q.pages.length &&
                          " · 第 " + q.pages.join("、") + " 页"}
                      </small>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p>当前分片没有可以重新复核的题目。</p>
            )}
            {!!preview.data.skipped.length && (
              <ul aria-label="本次未选入的题目">
                {preview.data.skipped.map((q) => (
                  <li key={q.id}>
                    {q.title || q.id} · {skipReasons[q.reason] || q.reason}
                  </li>
                ))}
              </ul>
            )}
            <div className="trace-actions">
              {plan && (
                <Button
                  busy={busy}
                  disabled={preview.isFetching}
                  onClick={() => void start()}
                >
                  确认重跑复核
                </Button>
              )}
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => setOperation("")}
              >
                取消
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </section>
  );
}

function Opinion({ verdict }: { verdict?: Verdict }) {
  if (!verdict) return <p>暂无意见</p>;
  return (
    <>
      <p>
        {verdict.decision === "accept" ? "通过" : "需要核对"} · {verdict.reason}
      </p>
      {!!verdict.omit_tags?.length && (
        <p>建议移除标签 {verdict.omit_tags.join("、")}</p>
      )}
    </>
  );
}

export function AuditReplayComparison({
  jid,
  result,
}: {
  jid: number;
  result: AuditReplayResult;
}) {
  return (
    <section className="trace-recovery" aria-label="复核意见对照">
      <Link
        className="text-link"
        to={fileTask(jid, result.previous_job, result.previous_unit)}
      >
        原复核 · 第 {result.previous_unit + 1} 段
      </Link>
      {result.questions.map((q) => (
        <article key={q.id} className="trace-audit-question">
          <h4>
            <Link
              to={
                q.question
                  ? "/workspace/questions/" + q.question
                  : "/workspace/import/" +
                    jid +
                    "?candidate=" +
                    encodeURIComponent(q.id)
              }
            >
              {q.title}
            </Link>
          </h4>
          <small>
            {q.kind === "stored" ? "已入库" : "校对稿"}
            {q.versions && " · 题目 v" + q.versions.question_version}
            {q.versions?.answer_version &&
              " · 来源答案 v" + q.versions.answer_version}
            {q.versions?.has_original_answer &&
              !q.versions.answer_version &&
              " · 来源答案尚未绑定"}
            {!!q.pages.length && " · 第 " + q.pages.join("、") + " 页"}
          </small>
          {result.stale.includes(q.id) && (
            <p>该题已修改，这份意见基于旧版本。</p>
          )}
          <div className="trace-audit-opinions">
            <div>
              <strong>原复核意见</strong>
              <Opinion verdict={result.previous.find((v) => v.id === q.id)} />
            </div>
            <div>
              <strong>本次意见</strong>
              <Opinion verdict={result.verdicts.find((v) => v.id === q.id)} />
            </div>
          </div>
        </article>
      ))}
    </section>
  );
}
