import { Check, CircleAlert, Clock3, LoaderCircle } from "lucide-react";
import "./ImportProgress.css";

type GroupProgress = {
  status: string;
  done: number;
  total: number;
  parallel_running?: number;
  parallel_queued?: number;
  parallel_blocked?: number;
  parallel_delivered?: number;
};
export type ImportJobProgress = {
  scopes?: { state: string }[];
  status: string;
  progress: number;
  page_count: number;
  failed_pages?: number[];
  result_ids: number[];
  error?: string;
  options?: { automatic_request?: { reviewer?: string; answer?: string } };
  extraction?: GroupProgress & {
    stage: string;
    audit_progress?: GroupProgress | null;
    formatting?: number;
    format_running?: number;
    format_passed?: number;
    format_review?: number;
    pending: number;
    unassigned?: number;
    audit_requested: boolean;
    generate_requested: boolean;
    extracting_done: number;
    extracting_total: number;
    failed_answers: number[];
    waiting_answers: number;
    running_answers?: number;
    completed_answers: number;
    existing_answers?: number;
  };
};
type State = "done" | "active" | "waiting" | "attention";
const labels: Record<string, string> = {
  paused: "已暂停",
  interrupted: "等待恢复",
  failed: "处理失败",
  cancelled: "已取消",
  budget_exceeded: "旧任务已暂停",
};
function groupState(stage?: GroupProgress | null): State {
  if (!stage) return "waiting";
  if (
    labels[stage.status] ||
    (stage.parallel_blocked &&
      !stage.parallel_running &&
      !stage.parallel_queued)
  )
    return "attention";
  return stage.status === "completed" ? "done" : "active";
}
function groupRunning(stage?: GroupProgress | null) {
  return stage?.status === "running" || !!stage?.parallel_running;
}
export function ImportProgress({ job: j }: { job: ImportJobProgress }) {
  const x = j.extraction,
    request = j.options?.automatic_request;
  const parsing = ["queued", "processing"].includes(j.status),
    stored = j.result_ids?.length || 0;
  const failedPages = j.failed_pages?.length || 0;
  const scopeStatus = j.scopes?.some((s) => s.state === "cancelled")
    ? "已停止剩余处理"
    : j.scopes?.some((s) => s.state === "paused")
      ? "暂停派发"
      : "";
  const stages: { name: string; state: State; detail: string }[] = [];
  const add = (name: string, state: State, detail = "", inFlight = false) =>
    stages.push({
      name,
      state:
        scopeStatus &&
        state === "active" &&
        !(scopeStatus === "暂停派发" && inFlight)
          ? "waiting"
          : state,
      detail,
    });
  const interrupted = labels[j.status];
  add(
    "解析原文",
    interrupted
      ? "attention"
      : parsing
        ? "active"
        : failedPages
          ? "attention"
          : "done",
    j.status === "queued"
      ? scopeStatus || "排队中"
      : parsing
        ? j.progress + "%"
        : failedPages
          ? j.page_count -
            failedPages +
            "/" +
            j.page_count +
            " 页 · " +
            failedPages +
            " 页失败"
          : interrupted || j.page_count + " 页",
    j.status === "processing",
  );
  const audit = x?.stage === "独立复核";
  const concurrentAudit = x?.audit_progress;
  const reviewStep = audit ? x : concurrentAudit;
  const awaitingSource =
    concurrentAudit?.status === "queued" &&
    concurrentAudit.done === concurrentAudit.total;
  const running =
      (x?.parallel_running || 0) + (concurrentAudit?.parallel_running || 0),
    queued =
      (x?.parallel_queued || 0) + (concurrentAudit?.parallel_queued || 0),
    blocked =
      (x?.parallel_blocked || 0) + (concurrentAudit?.parallel_blocked || 0),
    delivered = x?.parallel_delivered || 0;
  const needsRecovery = blocked > 0 && !running && !queued;
  const state = groupState(x);
  const count = (n: number, total: number) =>
    total ? n + "/" + total + " 段" : "";
  const unassigned = x?.unassigned || 0;
  const assignedState =
    audit || (!x && j.status === "imported")
      ? "done"
      : !x && j.status === "ready"
        ? "attention"
        : state;
  add(
    "拆题分类",
    unassigned && assignedState === "done" ? "attention" : assignedState,
    x
      ? [
          count(x.extracting_done, x.extracting_total),
          delivered && !audit ? delivered + " 个分组已交付" : "",
          unassigned ? "待处理 " + unassigned + " 块原文" : "",
        ]
          .filter(Boolean)
          .join("\n")
      : failedPages && request
        ? "等待补齐原文"
        : j.status === "ready"
          ? "等待校对"
          : "",
    !audit && groupRunning(x),
  );
  if (audit || x?.audit_requested || request?.reviewer)
    add(
      "独立复核",
      awaitingSource
        ? "waiting"
        : reviewStep
          ? groupState(reviewStep)
          : j.error
            ? "attention"
            : "waiting",
      reviewStep
        ? [
            count(reviewStep.done, reviewStep.total),
            reviewStep.parallel_delivered
              ? reviewStep.parallel_delivered + " 个分组已交付"
              : "",
            awaitingSource ? "等待下一组拆题" : "",
          ]
            .filter(Boolean)
            .join("\n")
        : "",
      groupRunning(reviewStep),
    );
  const passed = x?.format_passed || 0,
    review = x?.format_review || 0,
    checking = x?.formatting || 0,
    formatRunning = Math.min(checking, x?.format_running || 0);
  if (passed + review + checking)
    add(
      "格式审查",
      checking
        ? formatRunning
          ? "active"
          : "waiting"
        : review
          ? "attention"
          : "done",
      [
        passed + " 通过",
        formatRunning ? formatRunning + " 处理中" : "",
        checking > formatRunning ? checking - formatRunning + " 等待" : "",
        review ? review + " 待核对" : "",
      ]
        .filter(Boolean)
        .join(" · "),
      !!formatRunning,
    );
  const saved = j.status === "imported",
    pending = x?.pending || 0;
  add(
    "入库",
    pending && (state === "done" || needsRecovery)
      ? "attention"
      : saved
        ? "done"
        : j.status === "importing" || stored
          ? "active"
          : "waiting",
    stored ? "已入库 " + stored + " 条" : saved ? "已处理" : "",
  );
  const failed = x?.failed_answers.length || 0,
    waiting = x?.waiting_answers || 0,
    answerRunning = Math.min(waiting, x?.running_answers || 0),
    complete = (x?.completed_answers || 0) + (x?.existing_answers || 0);
  if (request?.answer || x?.generate_requested || failed + waiting + complete)
    add(
      "补充答案",
      waiting
        ? answerRunning
          ? "active"
          : "waiting"
        : failed
          ? "attention"
          : saved
            ? "done"
            : "waiting",
      waiting + failed + complete
        ? [
            complete + "/" + (waiting + failed + complete) + " 份",
            answerRunning ? answerRunning + " 处理中" : "",
            waiting > answerRunning ? waiting - answerRunning + " 等待" : "",
          ]
            .filter(Boolean)
            .join(" · ")
        : saved
          ? "无需补充"
          : "",
      !!answerRunning,
    );
  function summary() {
    if (scopeStatus === "暂停派发")
      return [
        scopeStatus,
        j.status === "processing" ? "原文识别仍在处理" : "",
        groupRunning(x) ||
        groupRunning(concurrentAudit) ||
        formatRunning ||
        answerRunning
          ? "已开始的模型任务仍在处理"
          : "",
      ]
        .filter(Boolean)
        .join(" · ");
    if (scopeStatus) return scopeStatus;
    if (interrupted) return interrupted;
    if (parsing) return j.status === "queued" ? "等待识别" : "正在识别";
    if (x && labels[x.status] && !concurrentAudit) return labels[x.status];
    if (needsRecovery)
      return [
        stored ? "部分完成" : "等待分组恢复",
        stored ? stored + " 条已入库" : "",
        blocked + " 个分组待恢复",
      ]
        .filter(Boolean)
        .join(" · ");
    if (x && (running || queued || blocked))
      return [
        concurrentAudit?.total && !awaitingSource ? "拆题与复核" : x.stage,
        running ? running + " 个分组执行中" : "",
        queued ? queued + " 个分组排队" : "",
        blocked ? blocked + " 个分组待恢复" : "",
      ]
        .filter(Boolean)
        .join(" · ");
    if (x && state === "active")
      return (x.status === "queued" ? "等待" : "正在") + x.stage;
    if (checking)
      return formatRunning ? "正在审查 Markdown" : "等待 Markdown 审查";
    if (waiting) return answerRunning ? "生成答案中" : "等待生成答案";
    if (failed) return "答案待处理";
    if (failedPages) return "部分页面待重识别";
    if (j.error) return "需要检查";
    if (review) return "Markdown 格式待核对";
    if (unassigned || pending)
      return [
        unassigned ? unassigned + " 块原文待处理" : "",
        pending > unassigned ? pending - unassigned + " 道题待校对" : "",
      ]
        .filter(Boolean)
        .join(" · ");
    if (j.status === "importing") return "入库中";
    return saved ? "已入库" : "待校对";
  }
  const tone = stages.some((s) => s.state === "active")
    ? "active"
    : !scopeStatus &&
        saved &&
        !pending &&
        !unassigned &&
        !failed &&
        !checking &&
        !waiting &&
        !j.error &&
        !stages.some((s) => s.state === "attention")
      ? "done"
      : "attention";
  const fraction = parsing
    ? j.progress
    : x && state === "active" && x.total
      ? Math.round((x.done * 100) / x.total)
      : waiting
        ? Math.round(
            ((complete + failed) * 100) / (waiting + complete + failed),
          )
        : null;
  return (
    <div className="intake-progress">
      <div className="intake-status" data-state={tone}>
        {summary()}
        {!scopeStatus && fraction !== null && (
          <progress aria-label="当前阶段进度" value={fraction} max={100} />
        )}
      </div>
      <ol aria-label="导入进度">
        {stages.map(({ name, state, detail }) => {
          const Icon = {
            done: Check,
            active: LoaderCircle,
            attention: CircleAlert,
            waiting: Clock3,
          }[state];
          return (
            <li
              key={name}
              data-state={state}
              aria-current={state === "active" ? "step" : undefined}
            >
              <span>
                <Icon size={14} aria-hidden="true" />
              </span>
              <b>{name}</b>
              <small>
                {detail ||
                  {
                    done: "完成",
                    active: "处理中",
                    attention: "待处理",
                    waiting: "等待",
                  }[state]}
              </small>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
