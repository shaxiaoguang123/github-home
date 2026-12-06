import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, post, refresh } from "../lib/api";
import { operationId } from "../lib/intake";
import { resumeModel } from "../lib/modelDispatch";
import { errorToast, toast } from "../lib/store";
import { importJobStates, importProblems } from "./ImportMonitor";
import { Button } from "./ui";

type Attempt = {
  id: number;
  status: string;
  attempt: number;
  error: string;
  model: string;
  prompt: number;
  current: boolean;
  adopted: boolean;
  prior_slot_seconds: number;
  result: {
    decision: "accept" | "review";
    reason: string;
    omit_tags?: string[];
  } | null;
};
const active = (job: Attempt) =>
  job.status === "queued" || job.status === "running";
const resumable = (job: Attempt) =>
  ["paused", "interrupted", "failed"].includes(job.status);
const summary = (job: Attempt) =>
  job.result
    ? job.result.decision === "accept"
      ? "通过"
      : "需核对"
    : importJobStates[job.status] || job.status;

export function CandidateAudit({
  jid,
  candidate,
  revision,
  disabled,
}: {
  jid: number;
  candidate: string;
  revision: number;
  disabled: boolean;
}) {
  const path = `/v3/imports/${jid}/candidate-audit`;
  const history = useQuery({
    queryKey: ["candidate-audit", jid, candidate, revision],
    queryFn: () =>
      api<Attempt[]>(path + "?candidate=" + encodeURIComponent(candidate)),
    refetchInterval: (q) => (q.state.data?.some(active) ? 1500 : false),
  });
  const [busy, setBusy] = useState(false);
  const request = useRef<string | null>(null);
  const jobs = history.data ?? [];
  const job =
    jobs.find(
      (j) => active(j) || j.status === "paused" || j.status === "interrupted",
    ) || jobs[0];
  const waiting =
    job &&
    (active(job) || job.status === "paused" || job.status === "interrupted");

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      await history.refetch();
    } catch (error) {
      errorToast(error);
    } finally {
      setBusy(false);
    }
  }

  async function start() {
    const cfg = await api<{
      roles: { review?: string; text?: string };
      models: { id: string; provider_id: string; model_id: string }[];
      providers: { id: string; base_url: string }[];
      active_profiles: Record<string, string>;
    }>("/ai/config");
    const model = cfg.models.find(
      (m) => m.id === (cfg.roles.review || cfg.roles.text),
    );
    const provider = cfg.providers.find((p) => p.id === model?.provider_id);
    if (!model || !provider) throw new Error("请在模型服务中绑定复核模型");
    if (
      !confirm(
        `将本题已保存的题干、答案、分类标签以及原文和相邻块发送至 ${provider.base_url} / ${model.model_id}。本次复核可能产生费用，结果由你采用。继续？`,
      )
    )
      return;
    request.current ??= operationId();
    await post(path, {
      candidate,
      revision,
      profile: cfg.active_profiles[model.id],
      operation: request.current,
    });
    request.current = null;
    await refresh("monitor", "import");
  }

  return (
    <section aria-label="单题独立复核">
      <div className="sr-controls">
        <Button
          variant="secondary"
          size="sm"
          disabled={disabled || busy || waiting || !history.isSuccess}
          onClick={() => void run(start)}
        >
          {job ? "重新独立复核本题" : "仅独立复核本题"}
        </Button>
        {job && (
          <span role="status">
            #{job.id} · {summary(job)}
            {!!job.prior_slot_seconds &&
              " · 原请求暂占执行槽约 " + job.prior_slot_seconds + " 秒"}
          </span>
        )}
      </div>
      {history.isError && (
        <p role="alert">
          复核记录读取失败。
          <Button
            size="sm"
            variant="ghost"
            onClick={() => void history.refetch()}
          >
            重试读取
          </Button>
        </p>
      )}
      {job && (
        <>
          <p className="muted">
            {job.model} · 提示词 v{job.prompt}
          </p>
          {!job.current && <p>草稿或原文归属已变更，此次结果留档。</p>}
          {job.result && <p>{job.result.reason}</p>}
          {!!job.result?.omit_tags?.length && (
            <p>标签建议 · 核对 {job.result.omit_tags.join("、")}</p>
          )}
          {job.error && (
            <p role="alert">{importProblems[job.error] || job.error}</p>
          )}
          {job.adopted && job.current && <p>复核意见已采用，等待确认入库。</p>}
          <div className="sr-controls">
            {job.current && job.result && !job.adopted && (
              <Button
                size="sm"
                disabled={disabled || busy}
                onClick={() =>
                  void run(async () => {
                    await post(path + "/" + job.id + "/adopt");
                    await refresh("import-review", "monitor", "import");
                    toast("已采用本题复核意见");
                  })
                }
              >
                采用复核意见
              </Button>
            )}
            {job.current && resumable(job) && (
              <Button
                size="sm"
                variant="secondary"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await resumeModel(job.id, job.attempt, job.error);
                    await refresh("monitor");
                  })
                }
              >
                {job.error === "result_unknown"
                  ? "核对后重发复核"
                  : "继续本次复核"}
              </Button>
            )}
            {waiting && (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await post(`/ai/jobs/${job.id}/cancel`);
                    await refresh("monitor");
                  })
                }
              >
                取消本次复核
              </Button>
            )}
          </div>
          {jobs.length > 1 && (
            <details>
              <summary>以往复核 · {jobs.length - 1} 次</summary>
              <ul>
                {jobs
                  .filter((j) => j.id !== job.id)
                  .map((j) => (
                    <li key={j.id}>
                      #{j.id} · {summary(j)}
                      {j.result && " · " + j.result.reason}
                    </li>
                  ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
