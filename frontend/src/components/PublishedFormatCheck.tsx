import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, post, refresh } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { operationId } from "../lib/intake";
import { changedLines } from "./RevisionChanges";
import { Button, ErrorState, Loading } from "./ui";
import { Markdown } from "./markdown/Deferred";

type Field = "stem" | "answer";
type Proposal = {
  draft: string;
  reason: string;
  issues: { code: string; field: string; line: number }[];
  decision: "pass" | "repair" | "review";
  applicable: boolean;
};
type Check = {
  id: number;
  status: string;
  error: string;
  previous: string;
  proposal: Proposal | null;
  superseded: boolean;
  applied: boolean;
};
type Plan = {
  title: string;
  saved: {
    source: string;
    version: number;
    visibility: string;
    locked: boolean;
  };
  expected: string;
  model: { id: string; destination: string; profile: string } | null;
  available: boolean;
  history: Check[];
};

const active = new Set(["queued", "running", "paused", "interrupted"]);
const statuses: Record<string, string> = {
  queued: "等待模型",
  running: "复查中",
  paused: "已暂停",
  interrupted: "中断，查看执行记录",
  failed: "复查失败",
  completed: "已完成",
  cancelled: "已取消",
};

export function PublishedFormatCheck({
  jid,
  rid,
  field,
  issueLabel,
}: {
  jid: number;
  rid: number;
  field: Field;
  issueLabel: (code: string) => string;
}) {
  const [open, toggle] = useState(false);
  const [busy, setBusy] = useState(false);
  const [selected, select] = useState(0);
  const operation = useRef<{ key: string; id: string } | null>(null);
  const path = "/v3/imports/" + jid + "/format/" + rid + "/published-recheck";
  const q = useQuery({
    queryKey: ["published-format", jid, rid, field],
    queryFn: () => api<Plan>(path + "?field=" + field),
    enabled: open,
    refetchInterval: (query) =>
      query.state.data?.history.some((run) =>
        ["queued", "running"].includes(run.status),
      )
        ? 1800
        : false,
  });
  const scope = field === "stem" ? "已入库题干" : "已绑定来源答案";
  const plan = q.data;
  const run = plan?.history.find((x) => x.id === selected) || plan?.history[0];
  const proposal = run?.proposal;
  const difference =
    run && proposal ? changedLines(run.previous, proposal.draft) : null;

  async function send() {
    if (!plan?.model) return;
    const key = plan.expected + plan.model.profile;
    if (operation.current?.key !== key)
      operation.current = { key, id: operationId() };
    setBusy(true);
    try {
      const response = await post<{ job_id: number }>(path, {
        field,
        expected: plan.expected,
        profile: plan.model.profile,
        operation: operation.current.id,
      });
      operation.current = null;
      select(response.job_id);
      await refresh("published-format", "monitor", "import");
      toast("已提交该字段的复查");
    } catch (error) {
      errorToast(error);
      await q.refetch();
    } finally {
      setBusy(false);
    }
  }

  async function adopt() {
    if (!run || !plan) return;
    if (plan.saved.visibility === "public") {
      const warning =
        field === "stem"
          ? "公开题目会显示新正文。"
          : "保存后这份参考答案转为私有。";
      if (!confirm(warning + "确认保存新版本？")) return;
    }
    setBusy(true);
    try {
      await post(path + "/" + run.id + "/adopt", {});
      await refresh(
        "published-format",
        "question",
        "content",
        "answer-library",
        "existing-format",
        "monitor",
      );
      toast("已采用排版并保存新版本");
    } catch (error) {
      errorToast(error);
      await q.refetch();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="format-recheck">
      <Button
        variant="secondary"
        aria-expanded={open}
        onClick={() => toggle(!open)}
      >
        {open ? "收起入库后复查" : "复查" + scope + "排版"}
      </Button>
      {open &&
        (q.isError ? (
          <ErrorState error={q.error} />
        ) : !plan ? (
          <Loading />
        ) : (
          <>
            <h4>
              {scope} · 版本 {plan.saved.version}
            </h4>
            {plan.model ? (
              <p>
                仅发送题名和这个字段至 {plan.model.destination} /{" "}
                {plan.model.id}，可能产生费用。
              </p>
            ) : (
              <p>请先在模型服务绑定默认文本模型。</p>
            )}
            <details>
              <summary>查看将发送的内容</summary>
              <strong>{plan.title}</strong>
              <pre>{plan.saved.source || "空"}</pre>
            </details>
            {!plan.available && <p>所选字段为空或过长。</p>}
            <Button
              disabled={
                busy ||
                !plan.model ||
                !plan.available ||
                plan.history.some((x) => active.has(x.status))
              }
              onClick={() => void send()}
            >
              确认发送复查
            </Button>
            {run && (
              <div className="format-recheck-history">
                <label>
                  复查记录{" "}
                  <select
                    value={run.id}
                    onChange={(e) => select(+e.target.value)}
                  >
                    {plan.history.map((x) => (
                      <option key={x.id} value={x.id}>
                        #{x.id} · {statuses[x.status] || x.status}
                      </option>
                    ))}
                  </select>
                </label>
                <p role="status">
                  {run.applied
                    ? "已保存为新版本"
                    : run.superseded
                      ? "内容已更新，此建议仅供对照"
                      : run.error === "result_unknown"
                        ? "结果未知，请在执行记录中确认是否重发"
                        : run.error === "source_changed"
                          ? "发送前版本已变化，请重新确认"
                          : statuses[run.status] || run.status}
                </p>
                {proposal && (
                  <>
                    <p>{proposal.reason}</p>
                    {proposal.issues.map((i, index) => (
                      <p key={index} className="form-error">
                        第 {i.line} 行 · {issueLabel(i.code)}
                      </p>
                    ))}
                    {difference && run.previous !== proposal.draft ? (
                      <>
                        <div className="trace-grid format-columns">
                          <div>
                            <h4>发送时的文本</h4>
                            <pre className="format-old">
                              {difference.previous}
                            </pre>
                          </div>
                          <div>
                            <h4>建议修改</h4>
                            <pre className="format-new">
                              {difference.current}
                            </pre>
                          </div>
                        </div>
                        <details>
                          <summary>查看建议的渲染结果</summary>
                          <Markdown content={proposal.draft} />
                        </details>
                      </>
                    ) : (
                      <p>没有排版改动。</p>
                    )}
                    {proposal.applicable &&
                      !run.applied &&
                      !run.superseded &&
                      !plan.saved.locked && (
                        <Button busy={busy} onClick={() => void adopt()}>
                          采用排版并保存新版本
                        </Button>
                      )}
                    {!proposal.applicable && proposal.decision !== "pass" && (
                      <p>请在题目编辑器核对内容。</p>
                    )}
                  </>
                )}
              </div>
            )}
          </>
        ))}
    </section>
  );
}
