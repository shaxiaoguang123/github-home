import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, post, refresh } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState, Loading, Modal } from "./ui";

type AnswerIssue = {
  question: number;
  job?: number;
  reason: string;
  retryable: boolean;
};

type Plan = {
  expected: string;
  destination: string;
  model: string;
  repair: boolean;
  waiting_reason: string;
  questions: { id: number; title: string }[];
  remaining: number;
};

const reasons: Record<string, string> = {
  not_queued: "补答案任务尚未创建",
  format_review: "生成稿待 Markdown 校对",
  result_unknown: "请求结果未知，需核对是否重发",
  source_changed: "题目已有新版本",
  profile_changed: "原模型配置已变化",
  http_401: "模型服务拒绝了凭据",
  http_403: "模型服务拒绝访问",
  http_402: "模型服务余额不足",
  quota_exhausted: "模型服务额度不足",
  credential_unavailable: "模型服务凭据不可用",
  paused: "任务已暂停",
  interrupted: "任务等待恢复",
  cancelled: "任务已取消",
  context_limit: "题干超过模型上下文",
};

export function ImportAnswerRecovery({
  jid,
  issues,
  titles,
}: {
  jid: number;
  issues: AnswerIssue[];
  titles: Record<number, string>;
}) {
  const [selected, select] = useState<number | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const path = "/v3/imports/" + jid + "/answer-recovery";
  const preview = useQuery({
    queryKey: ["import-answer-recovery", jid, selected],
    queryFn: () =>
      api<{ plan: Plan | null }>(
        path + (selected ? "?question=" + selected : ""),
      ),
    enabled: selected !== undefined,
  });
  const plan = preview.data?.plan;
  const canRetry = issues.some((item) => item.retryable);

  async function recover() {
    if (!plan) return;
    setBusy(true);
    try {
      const result = await post<{ jobs: number[] }>(path, {
        question: selected ?? null,
        expected: plan.expected,
      });
      select(undefined);
      toast("已为 " + result.jobs.length + " 道题排队补答案");
      await refresh(
        "imports",
        "import",
        "import-batch",
        "monitor",
        "import-answer-recovery",
      );
    } catch (error) {
      errorToast(error);
      void preview.refetch();
    } finally {
      setBusy(false);
    }
  }

  if (!issues.length && selected === undefined) return null;
  return (
    <>
      {!!issues.length && (
        <details>
          <summary>{issues.length} 道题的参考答案待处理</summary>
          <ul className="import-answer-issues">
            {issues.map((item) => (
              <li key={item.question}>
                <Link to={"/workspace/questions/" + item.question}>
                  {titles[item.question] || "题目 #" + item.question}
                </Link>
                <p>{reasons[item.reason] || "补答案失败"}</p>
                <div className="v3-controls">
                  {item.retryable && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => select(item.question)}
                    >
                      仅补本题
                    </Button>
                  )}
                  {item.reason === "format_review" ? (
                    <a className="text-link" href="#import-markdown-review">
                      查看 Markdown 审查
                    </a>
                  ) : item.job ? (
                    <Link
                      className="text-link"
                      to={
                        "/workspace/import/" +
                        jid +
                        "?task=" +
                        item.job +
                        "&unit=1"
                      }
                    >
                      查看执行记录
                    </Link>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}
      {canRetry && (
        <Button variant="secondary" onClick={() => select(null)}>
          重试缺失参考答案
        </Button>
      )}
      <Modal
        open={selected !== undefined}
        onOpenChange={(open) => {
          if (!open && !busy) select(undefined);
        }}
        title="补答案发送确认"
        description="只为本次确认的题目生成参考答案草稿。"
      >
        {preview.isError ? (
          <ErrorState
            error={preview.error}
            retry={() => void preview.refetch()}
          />
        ) : !preview.data ? (
          <Loading />
        ) : plan ? (
          <>
            <p>
              将下列 {plan.questions.length} 道题的题名和正文发送至{" "}
              {plan.destination} / {plan.model}。
              {plan.repair && "复杂排版可能由同一模型继续审查和整理。"}
              模型服务按实际用量计费。
            </p>
            {plan.waiting_reason && (
              <p role="status">
                {plan.waiting_reason}。{" "}
                <Link to="/workspace/models">查看模型服务</Link>
              </p>
            )}
            <ol>
              {plan.questions.map((q) => (
                <li key={q.id}>{q.title}</li>
              ))}
            </ol>
            {!!plan.remaining && (
              <p>另有 {plan.remaining} 道题可在本次排队后继续提交。</p>
            )}
            <div className="v3-controls">
              <Button
                busy={busy}
                disabled={preview.isFetching}
                onClick={() => void recover()}
              >
                确认补答案
              </Button>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => select(undefined)}
              >
                取消
              </Button>
            </div>
          </>
        ) : (
          <p>
            当前没有可以重新生成的参考答案。可在执行记录或 Markdown
            审查中查看已有任务。
          </p>
        )}
      </Modal>
    </>
  );
}
