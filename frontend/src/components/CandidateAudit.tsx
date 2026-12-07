import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, post, refresh } from "../lib/api";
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
  versions?: SourceVersions | null;
  result: {
    decision: "accept" | "review";
    reason: string;
    omit_tags?: string[];
  } | null;
};
type SourceVersions = {
  question_version: number;
  document_version: string;
  answer_entry_id: number | null;
  answer_version: number | null;
  has_original_answer: boolean;
};
type AuditHistory = {
  jobs: Attempt[];
  versions?: SourceVersions;
  expected?: string;
};
type AuditTarget =
  | { jid: number; candidate: string; revision: number; disabled: boolean }
  | { questionId: number; sourceId: number };

function versionLabel(v: SourceVersions) {
  const answer =
    v.answer_entry_id != null
      ? `来源答案 #${v.answer_entry_id} v${v.answer_version}`
      : v.has_original_answer
        ? "此来源尚无绑定答案"
        : "原文无答案";
  return `题目 v${v.question_version} · ${answer} · 文档 ${v.document_version.slice(0, 8)}`;
}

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

export function CandidateAudit(target: AuditTarget) {
  const draft = "candidate" in target ? target : null;
  const path =
    "sourceId" in target
      ? `/v3/answers/${target.questionId}/document-sources/${target.sourceId}/audit`
      : `/v3/imports/${target.jid}/candidate-audit`;
  const actions = draft ? "sr-controls" : "answer-actions";
  const history = useQuery({
    queryKey: ["candidate-audit", path, draft?.candidate, draft?.revision],
    queryFn: async (): Promise<AuditHistory> =>
      draft
        ? {
            jobs: await api<Attempt[]>(
              path + "?candidate=" + encodeURIComponent(draft.candidate),
            ),
          }
        : api<AuditHistory>(path),
    refetchInterval: (q) => (q.state.data?.jobs.some(active) ? 1500 : false),
  });
  const [busy, setBusy] = useState(false);
  const request = useRef<string | null>(null);
  const jobs = history.data?.jobs ?? [];
  const versions = history.data?.versions;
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
      if (error instanceof ApiError && error.status === 409)
        await history.refetch();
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
    const scope = draft
      ? "本题已保存的题干、答案、分类标签以及原文和相邻块"
      : "当前题干、此来源绑定的答案、分类标签以及所选文档的原文和相邻块";
    const snapshot = versions ? "\n" + versionLabel(versions) : "";
    if (
      !confirm(
        `将${scope}发送至 ${provider.base_url} / ${model.model_id}。${snapshot}\n本次复核可能产生费用。继续？`,
      )
    )
      return;
    request.current ??= operationId();
    await post(path, {
      ...(draft
        ? { candidate: draft.candidate, revision: draft.revision }
        : { expected: history.data?.expected }),
      profile: cfg.active_profiles[model.id],
      operation: request.current,
    });
    request.current = null;
    await refresh("monitor", "import");
  }

  return (
    <section aria-label={draft ? "单题独立复核" : "已入库来源复核"}>
      {history.isLoading && <p role="status">正在读取复核记录…</p>}
      {versions && <p className="muted">当前 · {versionLabel(versions)}</p>}
      <div className={actions}>
        <Button
          variant="secondary"
          size="sm"
          disabled={draft?.disabled || busy || waiting || !history.isSuccess}
          onClick={() => void run(start)}
        >
          {draft
            ? job
              ? "重新独立复核本题"
              : "仅独立复核本题"
            : job
              ? "重新复核此来源"
              : "开始复核此来源"}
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
          {!job.current && (
            <p>
              {draft
                ? "草稿或原文归属已变更，此次结果留档。"
                : "题目、答案或原文归属已变更，此次结果留档。"}
            </p>
          )}
          {job.versions && !job.current && (
            <p className="muted">该次复核 · {versionLabel(job.versions)}</p>
          )}
          {job.result && <p>{job.result.reason}</p>}
          {!!job.result?.omit_tags?.length && (
            <p>标签建议 · 核对 {job.result.omit_tags.join("、")}</p>
          )}
          {job.error && (
            <p role="alert">{importProblems[job.error] || job.error}</p>
          )}
          {job.adopted && job.current && <p>复核意见已采用，等待确认入库。</p>}
          <div className={actions}>
            {draft && job.current && job.result && !job.adopted && (
              <Button
                size="sm"
                disabled={draft.disabled || busy}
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
                      {j.versions && " · " + versionLabel(j.versions)}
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
