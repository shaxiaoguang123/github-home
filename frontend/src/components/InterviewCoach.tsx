import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, post } from "../lib/api";
import { errorToast } from "../lib/store";
import { Button, ErrorState } from "./ui";

interface Coach {
  target: { provider: string; model: string; approval: string } | null;
  job: {
    id: number;
    status: string;
    error_code: string;
    submitted_answer: string;
    calls: number;
    max_calls: number;
    model: string;
    result: { quote: string; question: string } | null;
  } | null;
}
const states: Record<string, string> = {
  queued: "等待执行",
  running: "正在生成",
  completed: "已生成",
  cancelled: "已取消",
  paused: "已暂停",
  failed: "生成失败",
  interrupted: "执行中断",
  budget_exceeded: "预算已用完",
};
export function InterviewCoach({
  session,
  question,
  version,
  answer,
}: {
  session: string;
  question: number;
  version: number;
  answer: string;
}) {
  const [busy, setBusy] = useState(false);
  const path = `/practice/${session}/interview/${question}`;
  const query = useQuery({
    queryKey: ["interview-coach", session, question],
    queryFn: () => api<Coach>(path),
    refetchInterval: (q) =>
      ["queued", "running"].includes(q.state.data?.job?.status || "")
        ? 1800
        : false,
  });
  const { target, job } = query.data || {};
  const sameAnswer = job?.submitted_answer === answer;
  const reusable =
    sameAnswer && job && !["cancelled", "budget_exceeded"].includes(job.status);
  async function act(action: "ask" | "cancel" | "resume") {
    setBusy(true);
    try {
      if (action === "ask")
        await post(path, { answer, version, approval: target?.approval });
      else if (job) await post(`/ai/jobs/${job.id}/${action}`);
      await query.refetch();
    } catch (error) {
      errorToast(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="interview-coach" aria-label="模拟面试追问">
      <h3>模拟面试追问</h3>
      {query.isLoading && <p role="status">正在读取面试记录…</p>}
      {query.isError && (
        <ErrorState error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data &&
        (target ? (
          <>
            <p>
              向 {target.provider} / {target.model}{" "}
              发送题目标题和当前回答，获取一道追问。
            </p>
            {answer.length > 5000 && (
              <p>当前回答超过 5000 字，缩短后可发送。</p>
            )}
            <Button
              size="sm"
              variant="secondary"
              disabled={
                busy ||
                !answer.trim() ||
                !!reusable ||
                answer.length > 5000 ||
                !!(job && ["queued", "running"].includes(job.status))
              }
              onClick={() => void act("ask")}
            >
              {sameAnswer && job?.status === "completed"
                ? "已为当前回答生成追问"
                : "发送回答并生成追问"}
            </Button>
          </>
        ) : (
          <Link className="text-link" to="/workspace/settings?tab=ai">
            配置复盘模型
          </Link>
        ))}
      {job && (
        <div aria-live="polite">
          <p>
            {states[job.status] || job.status} · {job.model} · 调用 {job.calls}/
            {job.max_calls}
            {job.error_code && " · " + job.error_code}
          </p>
          {job.submitted_answer !== answer && <p>此追问对应此前提交的回答。</p>}
          {job.result && (
            <>
              <blockquote>{job.result.quote}</blockquote>
              <strong>{job.result.question}</strong>
            </>
          )}
          {["running", "queued"].includes(job.status) && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => void act("cancel")}
            >
              取消生成
            </Button>
          )}
          {["paused", "interrupted", "failed"].includes(job.status) && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => void act("resume")}
            >
              恢复生成
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
