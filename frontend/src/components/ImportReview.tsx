import { useRecoverableChanges } from "./DraftNavigation";
import { readDraft, clearDraft, writeDraft } from "../lib/privateDrafts";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExtractionControls, ImportAsContent } from "./ImportOptions";
import { api, ApiError, patch, post } from "../lib/api";
import { operationId } from "../lib/intake";
import { resumeModel } from "../lib/modelDispatch";
import { useDebounce } from "../lib/hooks";
import { errorToast, toast } from "../lib/store";
import type { Category } from "../lib/types";
import { Button, ErrorState, Field, Loading, Modal } from "./ui";
import { invalidateContent } from "../lib/contentApi";
import {
  ReviewQueue,
  flagLabels,
  type ReviewDraft as Draft,
} from "./ReviewQueue";
import { PageImageReview } from "./PageImageReview";
import { AnswerBlocks } from "./AnswerBlocks";
import { ReviewGaps } from "./ReviewGaps";
import { DelimitedInput } from "./DelimitedInput";
import { MarkdownEditor } from "./markdown/Editor";
import { Markdown } from "./markdown/Renderer";
import { DocumentPage, scanLayoutLabels, type DocumentIR } from "./DocumentPage";
import { QuestionComparison } from "./QuestionComparison";
import { CandidateAudit } from "./CandidateAudit";
import "./ImportReview.css";

type Review = {
  version: number;
  document_version?: string;
  latest_extraction_job_id?: number | null;
  jobs_document_version?: string;
  review_effort?: {
    saves: number;
    drafts_added: number;
    drafts_removed: number;
    title_changes: number;
    answer_changes: number;
    blocks_reassigned: number;
  };
  drafts: Draft[];
  unassigned: string[];
  ignored: { id: string; reason: string }[];
};
type Task = { id: number; draft?: string; revision?: number; purpose: string };
type Job = {
  status: string;
  progress_done: number;
  progress_total: number;
  calls: number;
  max_calls: number;
  tokens: number | null;
  token_budget: number;
  prompt_version: number;
  model: string;
  runs: {
    index: number;
    status: string;
    error_code?: string;
    latency_ms?: number;
  }[];
  error_code: string;
  attempt: number;
  results: {
    body_md?: string;
    category_id?: number | null;
    new_category?: string;
    tags?: string[];
    certainty?: string;
    rationale?: string;
  }[];
};
type Decision = {
  action:
    | "unselected"
    | "create_question"
    | "append_source_answer"
    | "link_existing"
    | "skip"
    | "defer";
  target_question_id: number | null;
  expected_duplicate_id?: number | null;
};
type Props = {
  jid: number;
  filename: string;
  ir: DocumentIR;
  categories: Category[];
};
const labels: Record<Decision["action"], string> = {
  unselected: "请选择处理方式",
  create_question: "新建题目",
  append_source_answer: "添加来源答案",
  link_existing: "仅关联已有题目",
  skip: "跳过此条",
  defer: "暂缓处理",
};
const emptyDecision = (d: Draft): Decision => ({
  action: d.duplicate_id ? "unselected" : "create_question",
  target_question_id: d.duplicate_id || null,
  expected_duplicate_id: d.duplicate_id ?? null,
});
function editable(d: Draft) {
  return {
    id: d.id,
    title: d.title,
    question_block_ids: d.question_block_ids,
    answer_block_ids: d.answer_block_ids,
    answer: d.answer,
    category_id: d.category_id,
    tags: d.tags,
  };
}
const activeJob = (state?: string) => state === "running" || state === "queued";
const jobLabels: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  completed: "完成",
  failed: "失败",
  paused: "已暂停",
  cancelled: "已取消",
  interrupted: "已中断",
  budget_exceeded: "旧任务已暂停，可在导入详情继续",
};
export function ImportReview(props: Props) {
  const { jid } = props;
  const review = useQuery<Review>({
    queryKey: ["import-review", jid],
    queryFn: () => api(`/v2/import/${jid}/review`),
  });
  const version = review.data?.document_version;
  const fixed = useQuery<DocumentIR>({
    queryKey: ["document-ir", String(jid), version],
    queryFn: () => api(`/import/${jid}/ir?version=${version}`),
    enabled: !!version && version !== props.ir.document_version,
  });
  if (review.isError || fixed.isError)
    return <ErrorState error={review.error || fixed.error} />;
  if (
    !review.data ||
    (version && version !== props.ir.document_version && !fixed.data)
  )
    return <Loading />;
  return (
    <Workbench
      {...props}
      key={jid + ":" + (version || props.ir.document_version)}
      ir={
        version && version !== props.ir.document_version
          ? fixed.data!
          : props.ir
      }
      review={review.data}
    />
  );
}
function Workbench({
  jid,
  filename,
  ir,
  categories,
  review,
}: Props & { review: Review }) {
  const qc = useQueryClient(),
    path = `/v2/import/${jid}`,
    storageKey = `import-task:${jid}:${ir.document_version}`;
  const reviewKey = `review:${jid}:${ir.document_version}`;
  const [recovery] = useState(() =>
    readDraft<{ base: number; rows: Draft[]; ignored: string[] }>(reviewKey),
  );
  const [edits, setEdits] = useState<{ base: number; rows: Draft[] } | null>(
      recovery ? { base: recovery.base, rows: recovery.rows } : null,
    ),
    rows = edits?.rows || review.drafts;
  const contextKey = reviewKey + ":queue";
  const [context] = useState(() => {
    const stored = readDraft<{
      revision: number;
      selected: string;
      checked: string[];
      actions: Record<string, Decision>;
    }>(contextKey);
    return stored?.revision === review.version ? stored : null;
  });
  const requested = new URLSearchParams(location.search).get("candidate");
  useEffect(() => {
    if (!requested) return;
    const frame = requestAnimationFrame(() =>
      document
        .getElementById("review-editor")
        ?.scrollIntoView({ block: "start" }),
    );
    return () => cancelAnimationFrame(frame);
  }, [requested]);
  const initialSelection =
    requested && rows.some((d) => d.id === requested)
      ? requested
      : context?.selected || "";
  const [selected, setSelected] = useState(initialSelection),
    [block, setBlock] = useState(""),
    [page, setPage] = useState(
      () =>
        ir.blocks.find(
          (b) =>
            b.id ===
            (rows.find((d) => d.id === initialSelection) || rows[0])
              ?.question_block_ids[0],
        )?.page || 1,
    ),
    [part, setPart] = useState<"question" | "answer" | "block">("question"),
    [zoom, setZoom] = useState(100);
  const [trackedTask, setTask] = useState<Task | null>(() =>
    readDraft<Task>(storageKey),
  );
  const latestExtraction =
    review.jobs_document_version === ir.document_version
      ? review.latest_extraction_job_id
      : null;
  const task = useMemo(
    () =>
      latestExtraction && latestExtraction > (trackedTask?.id || 0)
        ? { id: latestExtraction, purpose: "extract" }
        : trackedTask,
    [latestExtraction, trackedTask],
  );
  const [checked, setChecked] = useState<string[]>(context?.checked || []),
    [actions, setActions] = useState<Record<string, Decision>>(
      context?.actions || {},
    ),
    [generate, setGenerate] = useState(false);
  const selectionRevision = useRef(review.version);
  const savedRevision = useRef(0);
  useEffect(() => {
    if (selectionRevision.current !== review.version) {
      selectionRevision.current = review.version;
      if (savedRevision.current !== review.version) {
        setChecked([]);
        setActions({});
        setDialog(false);
        clearDraft(contextKey);
        return;
      }
    }
    const ids = new Set(rows.map((d) => d.id));
    if (!checked.length && !selected && !Object.keys(actions).length) {
      clearDraft(contextKey);
      return;
    }
    writeDraft(contextKey, {
      revision: edits?.base ?? review.version,
      selected,
      checked: checked.filter((id) => ids.has(id)),
      actions: Object.fromEntries(
        Object.entries(actions).filter(([id]) => ids.has(id)),
      ),
    });
  }, [
    checked,
    selected,
    actions,
    review.version,
    edits?.base,
    contextKey,
    rows,
  ]);
  const [target, setTarget] = useState(""),
    [ignored, setIgnored] = useState<string[]>(recovery?.ignored || []),
    [dialog, setDialog] = useState(false),
    [comparison, setComparison] = useState<number | null>(null),
    [pending, setPending] = useState(false);
  const lock = useRef(false),
    receipt = useRef({ body: "", key: "" }),
    seen = useRef<number | null>(null);
  const blocks = useMemo(
    () => new Map(ir.blocks.map((b) => [b.id, b])),
    [ir.blocks],
  );
  const byId = useMemo(() => new Map(rows.map((d) => [d.id, d])), [rows]);
  const row = byId.get(selected) || rows[0],
    draftId = row?.id;
  const currentPage = ir.pages.find((p) => p.page === page) || ir.pages[0];
  const action = row ? actions[row.id] || emptyDecision(row) : null;
  const [questionQuery, setQuestionQuery] = useState("");
  const query = useDebounce(questionQuery.trim());
  const lookup = useQuery<{ items: { id: number; title: string }[] }>({
    queryKey: ["review-target-question", query],
    queryFn: () =>
      api(`/content?kind=question&page_size=20&q=${encodeURIComponent(query)}`),
    enabled:
      !!query &&
      (action?.action === "link_existing" ||
        action?.action === "append_source_answer"),
  });
  const shape = (r: Draft) => r.question_block_ids.concat(r.answer_block_ids);
  const source = (ids: string[]) =>
    ids.map((v) => blocks.get(v)?.raw_text || "").join("\n");
  const allowed = useMemo(
    () =>
      new Set([
        ...review.unassigned,
        ...review.ignored.map((i) => i.id),
        ...review.drafts.flatMap((d) => [
          ...d.question_block_ids,
          ...d.answer_block_ids,
        ]),
      ]),
    [review],
  );
  const remaining = useMemo(() => {
    const assigned = new Set(
      rows.flatMap((d) => [...d.question_block_ids, ...d.answer_block_ids]),
    );
    return [...allowed].filter(
      (id) =>
        !assigned.has(id) &&
        !ignored.includes(id) &&
        !review.ignored.some((i) => i.id === id),
    );
  }, [rows, allowed, ignored, review.ignored]);
  const remainingIds = useMemo(() => new Set(remaining), [remaining]);
  const [removed, setRemoved] = useState<
    Record<string, { draft: string; edited: boolean }>
  >({});
  const job = useQuery<Job>({
    queryKey: ["import-task", task?.id],
    queryFn: () => api(`/ai/jobs/${task?.id}`),
    enabled: !!task,
    refetchInterval: (q) => (activeJob(q.state.data?.status) ? 1500 : false),
  });
  const running =
    !!task && (!job.data || activeJob(job.data.status)) && !job.isError;
  useEffect(() => {
    if (
      task &&
      job.data?.status === "completed" &&
      task.purpose === "extract" &&
      seen.current !== task.id
    ) {
      seen.current = task.id;
      for (const key of [
        "import",
        "imports",
        "content",
        "overview",
        "categories",
        "tags",
      ])
        void qc.invalidateQueries({ queryKey: [key] });
      void qc.invalidateQueries({ queryKey: ["import-review", jid] });
    }
  }, [task, job.data?.status, qc, jid]);
  function track(next: Task) {
    setTask(next);
    writeDraft(storageKey, next);
  }
  async function run(fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    try {
      await fn();
    } catch (e) {
      errorToast(e);
    } finally {
      lock.current = false;
      setPending(false);
    }
  }
  function edit(next: Draft[]) {
    setEdits({ base: edits?.base ?? review.version, rows: next });
  }
  function change(d: Partial<Draft>) {
    if (row) edit(rows.map((r) => (r.id === row.id ? { ...r, ...d } : r)));
  }
  function jump(id: string) {
    const b = blocks.get(id);
    if (b) {
      setPage(b.page);
      setBlock(id);
    }
  }
  function show(d: Draft) {
    setSelected(d.id);
    setPart("question");
    jump(d.question_block_ids[0]);
  }
  function locate(id: string, scope: typeof part = "block") {
    if (row) setSelected(row.id);
    setPart(scope);
    jump(id);
    requestAnimationFrame(() => {
      const panel = document.getElementById("review-source");
      const target = panel?.querySelector(
        `[data-source-block="${CSS.escape(id)}"]`,
      );
      panel
        ?.querySelector<HTMLSelectElement>(".document-block-choice select")
        ?.focus({ preventScroll: true });
      (
        target ??
        panel?.querySelector(".document-selection") ??
        panel
      )?.scrollIntoView({ block: "center", inline: "nearest" });
    });
  }
  function pick(id: string) {
    jump(id);
    const owner = rows.find((d) => shape(d).includes(id));
    if (owner) {
      setSelected(owner.id);
      setPart(owner.question_block_ids.includes(id) ? "question" : "answer");
    }
  }
  function ordered(ids: string[]) {
    return [...new Set(ids)].sort(
      (a, b) => blocks.get(a)!.order - blocks.get(b)!.order,
    );
  }
  function moveBlock(
    to: string,
    role: "new" | "question" | "answer" | "unassigned",
    blockId = block,
  ) {
    if (!allowed.has(blockId)) return;
    const dest = byId.get(to),
      owner = rows.find((d) => shape(d).includes(blockId));
    if ((role === "question" || role === "answer") && !dest) return;
    if (
      owner?.id === to &&
      (role === "answer"
        ? owner.answer_block_ids
        : owner.question_block_ids
      ).includes(blockId)
    )
      return;
    if (
      owner?.question_block_ids.length === 1 &&
      owner.question_block_ids[0] === blockId
    ) {
      toast("题目至少需要一个题干块。合并整题可使用合并按钮。", true);
      return;
    }
    const losingAnswer = owner?.answer_block_ids.includes(blockId);
    const edited =
      !!owner?.answer.trim() && owner.answer !== source(owner.answer_block_ids);
    if (losingAnswer && owner?.answer_block_ids.length === 1 && edited) {
      toast("请先复制并清空整理稿，或关联其他原文，再移出最后一块。", true);
      return;
    }
    const restoringEdit =
      removed[blockId]?.draft === to && removed[blockId].edited;
    setRemoved((previous) => {
      const next = { ...previous };
      if (owner && losingAnswer && role === "unassigned")
        next[blockId] = { draft: owner.id, edited };
      else delete next[blockId];
      return next;
    });
    const next = rows.map((d) => {
      if (d.id !== owner?.id && d.id !== to) return d;
      const q = d.question_block_ids.filter((b) => b !== blockId),
        a = d.answer_block_ids.filter((b) => b !== blockId);
      if (d.id === to && role === "answer") a.push(blockId);
      if (d.id === to && role === "question") q.push(blockId);
      return {
        ...d,
        question_block_ids: ordered(q),
        answer_block_ids: ordered(a),
        answer:
          !(d.id === to && restoringEdit) &&
          d.answer === source(d.answer_block_ids)
            ? source(ordered(a))
            : d.answer,
      };
    });
    setIgnored((ids) => ids.filter((id) => id !== blockId));
    if (role === "new") {
      const newRow: Draft = {
        id: crypto.randomUUID(),
        title: source([blockId]).slice(0, 500),
        answer: "",
        question_block_ids: [blockId],
        answer_block_ids: [],
        category_id: row?.category_id || null,
        tags: [],
      };
      next.push(newRow);
      show(newRow);
    } else if (dest) {
      setSelected(to);
      setPart(role === "question" ? "question" : "answer");
    }
    edit(next);
  }
  function merge() {
    const dest = byId.get(target);
    if (!row || !dest || dest.id === row.id) return;
    const stems = ordered([
      ...dest.question_block_ids,
      ...row.question_block_ids,
    ]);
    const answers = ordered([
      ...dest.answer_block_ids,
      ...row.answer_block_ids,
    ]);
    const both = [dest, row].sort(
      (a, b) =>
        blocks.get(a.question_block_ids[0])!.order -
        blocks.get(b.question_block_ids[0])!.order,
    );
    const mergedTitle = both.map((d) => d.title).join(" ");
    if (mergedTitle.length > 500) {
      toast("合并后题名超过 500 字，请先调整题名。原文块会完整保留。", true);
      return;
    }
    edit(
      rows
        .filter((d) => d.id !== row.id)
        .map((d) =>
          d.id === dest.id
            ? {
                ...d,
                question_block_ids: stems,
                answer_block_ids: answers,
                title: mergedTitle,
                answer: both.every(
                  (r) => r.answer === source(r.answer_block_ids),
                )
                  ? source(answers)
                  : both
                      .map((r) => r.answer)
                      .filter(Boolean)
                      .join("\n\n"),
              }
            : d,
        ),
    );
    show(dest);
    setChecked(checked.filter((id) => id !== row.id));
  }
  const dirty = !!edits || !!ignored.length,
    conflict = !!edits && edits.base !== review.version;
  const latest = useRef({ edits, ignored });
  latest.current = { edits, ignored };
  useRecoverableChanges(
    reviewKey,
    dirty ? { base: edits?.base ?? review.version, rows, ignored } : null,
    pending,
  );
  async function save() {
    if (!dirty) return review.version;
    if (conflict) throw new Error("草稿版本已改变，请重新载入后编辑");
    const saved = await patch<Review>(path + "/review", {
      expected_draft_revision: edits?.base ?? review.version,
      drafts: rows.map(editable),
      ...(ignored.length ? { ignored_block_ids: ignored } : {}),
    });
    void qc.invalidateQueries({ queryKey: ["import", String(jid)] });
    savedRevision.current = saved.version;
    qc.setQueryData(["import-review", jid], saved);
    if (latest.current.edits !== edits || latest.current.ignored !== ignored) {
      setEdits({
        base: saved.version,
        rows: latest.current.edits?.rows || rows,
      });
      setIgnored(latest.current.ignored.filter((id) => !ignored.includes(id)));
      throw new Error("此前修改已保存；后续编辑仍待保存");
    }
    clearDraft(reviewKey);
    setEdits(null);
    setIgnored([]);
    return saved.version;
  }
  const proposal =
    task?.purpose === "classify" &&
    task.draft === row?.id &&
    job.data?.status === "completed"
      ? job.data.results[0]
      : undefined;
  async function classify() {
    if (!row || dirty) return;
    const cfg = await api<{
      roles: { text?: string };
      models: { id: string; model_id: string; provider_id: string }[];
      providers: { id: string; base_url: string }[];
      active_profiles: Record<string, string>;
    }>("/ai/config");
    const model = cfg.models.find((m) => m.id === cfg.roles.text);
    const provider = cfg.providers.find((p) => p.id === model?.provider_id);
    if (!model || !provider) throw Error("请先绑定默认文本模型");
    if (
      !window.confirm(
        `仅将这道题已保存的题干、来源答案、分类和标签词表发送至 ${provider.base_url} / ${model.model_id}。可能计费，建议需手动采用。继续？`,
      )
    )
      return;
    const result = await post("/v3/imports/" + jid + "/classify", {
      candidate: row.id,
      revision: review.version,
      profile: cfg.active_profiles[model.id],
      operation: operationId(),
    });
    track({
      id: result.job_id,
      purpose: "classify",
      draft: row.id,
      revision: review.version,
    });
  }
  async function inspect(purpose: string) {
    if (!row) return;
    const rev = await save();
    const r = await post(path + "/inspect", {
      draft_id: row.id,
      purpose,
      expected_revision: rev,
    });
    track({ id: r.job_id, purpose, draft: row.id, revision: rev });
  }
  function checkMatches(
    fresh: Review | undefined,
    items: (Decision & { draft_id: string })[],
  ) {
    if (!fresh) return;
    const decisions = new Map(items.map((item) => [item.draft_id, item]));
    const changed = fresh.drafts.filter((d) => {
      const item = decisions.get(d.id);
      return (
        item &&
        !["skip", "defer"].includes(item.action) &&
        item.expected_duplicate_id !== (d.duplicate_id ?? null)
      );
    });
    if (!changed.length) return;
    setActions((previous) => {
      const next = { ...previous };
      for (const d of changed) delete next[d.id];
      return next;
    });
    setDialog(false);
    show(changed[0]);
    throw new Error(
      `${changed.length} 道题的题库匹配已更新，请核对入库方式再确认`,
    );
  }
  async function confirm() {
    if (rows.some((d) => checked.includes(d.id) && (actions[d.id] || emptyDecision(d)).action === "unselected"))
      throw new Error("请先为同名题选择处理方式");
    const version = await save();
    const items = rows
      .filter((d) => checked.includes(d.id))
      .map((d) => ({
        draft_id: d.id,
        expected_duplicate_id: null,
        ...(actions[d.id] || emptyDecision(d)),
      }));
    checkMatches(qc.getQueryData<Review>(["import-review", jid]), items);
    if (!items.length) throw new Error("请选择草稿");
    if (
      items.some(
        (i) =>
          ["link_existing", "append_source_answer"].includes(i.action) &&
          !i.target_question_id,
      )
    )
      throw new Error("请选择已存在的目标题号");
    const payload = {
      expected_draft_revision: version,
      items,
      generate_answers: generate,
    };
    const body = JSON.stringify(payload);
    if (receipt.current.body !== body)
      receipt.current = { body, key: crypto.randomUUID() };
    const r = await post(`/import/${jid}/confirm`, {
      ...payload,
      idempotency_key: receipt.current.key,
    }).catch(async (error) => {
      if (error instanceof ApiError && error.status === 409) {
        await qc.invalidateQueries({ queryKey: ["import-review", jid] });
        checkMatches(qc.getQueryData<Review>(["import-review", jid]), items);
      }
      throw error;
    });
    setDialog(false);
    setChecked([]);
    await qc.invalidateQueries({ queryKey: ["import-review", jid] });
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["import", String(jid)] }),
      qc.invalidateQueries({ queryKey: ["imports"] }),

      qc.invalidateQueries({ queryKey: ["question-document-sources"] }),
      invalidateContent(qc),
    ]);
    toast(`已处理 ${r.confirmed_draft_ids.length} 条草稿`);
  }
  const tones: Record<string, "question" | "answer" | "code"> = {};
  for (const id of row?.question_block_ids || []) tones[id] = "question";
  const marked =
    part === "question"
      ? row?.question_block_ids
      : part === "answer"
        ? row?.answer_block_ids
        : [];
  const markedPages = [...new Set(marked?.map((id) => blocks.get(id)!.page))];
  const choice = (d: Decision) => {
    if (row)
      setActions({
        ...actions,
        [row.id]: { ...d, expected_duplicate_id: row.duplicate_id ?? null },
      });
  };
  const openComparison = (
    event: MouseEvent<HTMLButtonElement>,
    id: number | null,
  ) => {
    event.currentTarget.focus({ preventScroll: true });
    setComparison(id);
  };
  const selections = rows.filter((d) => checked.includes(d.id));
  const assignedIds = new Set(rows.flatMap(shape));
  const ignoredRows = review.ignored.filter((i) => !assignedIds.has(i.id));
  const hold = row?.auto_hold;
  const premiseLocations = (row?.source_instruction_ids ?? []).filter((id, index, ids) => {
    const current = blocks.get(id);
    const previous = blocks.get(ids[index - 1]);
    return current && (!previous || current.order !== previous.order + 1);
  });
  const holdBlocks = hold
    ? review.unassigned.filter(
        (id) =>
          hold.block_ids?.includes(id) ||
          hold.pages.includes(blocks.get(id)?.page || 0),
      )
    : [];
  const settingsPanel = (
    <section className="sr-setup">
      <ExtractionControls
        jid={jid}
        documentVersion={ir.document_version}
        pageCount={ir.pages.length}
        revision={review.version}
        disabled={running || pending}
        dirty={dirty}
        run={run}
        onTrack={(id) => track({ id, purpose: "extract" })}
      />
      {task && (
        <div className="sr-controls" role="status">
          <strong>任务 #{task.id}</strong>
          {job.isError ? (
            <ErrorState error={job.error} />
          ) : (
            <span>
              {jobLabels[job.data?.status || "queued"]} ·{" "}
              {job.data?.progress_done || 0}/{job.data?.progress_total || 1}{" "}
              {job.data?.error_code}
            </span>
          )}
          {job.data && (
            <details className="sr-run">
              <summary>执行记录 · {job.data.calls} 次调用</summary>
              <p>
                {job.data.model} · 提示词 v{job.data.prompt_version} · Token{" "}
                {job.data.tokens ?? "用量未返回"}
              </p>
              <ol>
                {job.data.runs.map((r, i) => (
                  <li key={i}>
                    第 {r.index + 1} 段 · {r.error_code || r.status}
                    {r.latency_ms != null &&
                      ` · ${(r.latency_ms / 1000).toFixed(1)} 秒`}
                  </li>
                ))}
              </ol>
            </details>
          )}
          {job.data &&
            ["running", "queued", "failed", "interrupted", "paused"].includes(
              job.data.status,
            ) &&
            (activeJob(job.data.status)
              ? ["pause", "cancel"]
              : ["resume", "cancel"]
            ).map((a) => (
              <Button
                variant="ghost"
                key={a}
                disabled={pending}
                onClick={() =>
                  void run(async () => {
                    if (a === "resume")
                      await resumeModel(
                        task.id,
                        job.data!.attempt,
                        job.data!.error_code,
                      );
                    else await post(`/ai/jobs/${task.id}/${a}`);
                    await job.refetch();
                  })
                }
              >
                {{ pause: "暂停", cancel: "取消", resume: "继续" }[a]}
              </Button>
            ))}
        </div>
      )}
    </section>
  );
  return (
    <div className="smart-review">
      {(!review.version || running) && settingsPanel}
      {review.version > 0 && (
        <>
          <nav className="sr-jump" aria-label="复核面板">
            <a href="#review-source">查看原文</a>
            <a href="#review-editor">编辑草稿</a>
            <a href="#review-actions">处理所选</a>
          </nav>
          <div className="sr-workbench">
            <ReviewQueue
              rows={rows}
              checked={checked}
              active={draftId}
              setChecked={setChecked}
              show={show}
              available={remainingIds}
              pageFor={(id) => blocks.get(id)?.page}
            />

            <section id="review-source" className="sr-panel sr-source">
              <h2>
                原文{" "}
                <small>
                  第 {currentPage.page} / {ir.pages.length} 页
                </small>
              </h2>
              <div className="sr-controls">
                <Field label="阅读页码">
                  <select
                    value={currentPage.page}
                    onChange={(e) => setPage(+e.target.value)}
                  >
                    {ir.pages.map((p) => (
                      <option key={p.page} value={p.page}>
                        第 {p.page} 页
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="缩放">
                  <select
                    value={zoom}
                    onChange={(e) => setZoom(+e.target.value)}
                  >
                    {[100, 125, 150, 200].map((n) => (
                      <option key={n} value={n}>
                        {n}%
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
              <DocumentPage
                page={currentPage}
                blocks={ir.blocks}
                zoom={zoom}
                tones={tones}
                selectedIds={[...new Set([block, ...(marked || [])])]}
                onSelect={pick}
              />
              <a className="sr-back-editor" href="#review-editor">
                返回草稿
              </a>
              {currentPage.preview_url && (
                <PageImageReview
                  key={ir.document_version + ":" + currentPage.page}
                  jid={jid}
                  version={ir.document_version}
                  page={currentPage.page}
                  blocks={ir.blocks}
                  activeBlock={block}
                  draft={
                    row &&
                    row.answer_block_ids.some(
                      (id) => blocks.get(id)?.page === currentPage.page,
                    )
                      ? {
                          key: row.id,
                          label: "附到本题答案整理稿",
                          permits: (id) =>
                            !id || row.answer_block_ids.includes(id),
                          append: (md) =>
                            change({
                              answer: [row.answer, md]
                                .filter(Boolean)
                                .join("\n\n"),
                            }),
                        }
                      : undefined
                  }
                />
              )}
              {!!remaining.length && (
                <Field label={`未归属原文（${remaining.length}）`}>
                  <select
                    value={remaining.includes(block) ? block : ""}
                    onChange={(e) => jump(e.target.value)}
                  >
                    <option value="">选择文字块</option>
                    {remaining.map((id) => (
                      <option key={id} value={id}>
                        {id} · {source([id]).slice(0, 50)}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
              {block && allowed.has(block) && (
                <div className="sr-controls">
                  <Button
                    variant="secondary"
                    onClick={() => moveBlock("", "new")}
                  >
                    以此块拆出新题
                  </Button>
                  {row && !row.question_block_ids.includes(block) && (
                    <Button
                      variant="secondary"
                      onClick={() => moveBlock(row.id, "question")}
                    >
                      接到本题题干
                    </Button>
                  )}
                  {row && !row.answer_block_ids.includes(block) && (
                    <Button
                      variant="secondary"
                      onClick={() => moveBlock(row.id, "answer")}
                    >
                      接到本题答案
                    </Button>
                  )}
                  {assignedIds.has(block) && (
                    <Button
                      variant="ghost"
                      onClick={() => moveBlock("", "unassigned")}
                    >
                      退回待分配
                    </Button>
                  )}
                  {remaining.includes(block) && (
                    <Button
                      variant="ghost"
                      onClick={() => setIgnored([...ignored, block])}
                    >
                      忽略此块
                    </Button>
                  )}
                </div>
              )}
              {ignoredRows.length > 0 && (
                <details>
                  <summary>未纳入题目的原文 · {ignoredRows.length} 块</summary>
                  <div className="sr-scroll">
                    {ignoredRows.map((v) => {
                      const scanLayout = blocks.get(v.id)?.scan_layout;
                      return (
                        <button key={v.id} onClick={() => jump(v.id)}>
                          {v.id} ·{" "}
                          {v.reason === "outside_replay"
                            ? "本次重拆范围之外"
                            : v.reason === "citation"
                              ? "参考文献 · 随题入库"
                              : v.reason === "markdown_reference"
                                ? "Markdown 链接定义 · 保留原文"
                              : v.reason === "source_layout"
                                ? (scanLayout ? scanLayoutLabels[scanLayout] : "原文排版标记")
                                : v.reason}
                        </button>
                      );
                    })}
                  </div>
                </details>
              )}
            </section>
            <section id="review-editor" className="sr-panel">
              <h2>
                草稿审查 <small>{dirty ? "修改待保存" : "已同步"}</small>
              </h2>
              {row && action ? (
                <div key={row.id} className="sr-editor">
                  {(!!row.chapter ||
                    !!blocks.get(row.question_block_ids[0])?.chapter_path
                      .length) && (
                    <small>
                      {row.chapter ||
                        blocks
                          .get(row.question_block_ids[0])
                          ?.chapter_path.join(" / ")}
                    </small>
                  )}
                  {hold && (
                    <section aria-label="上次自动入库检查">
                      <strong>上次自动入库时需要核对</strong>
                      <ul>
                        {hold.reasons.map((reason) => (
                          <li key={reason}>
                            {flagLabels[reason] || reason}
                            {reason === "page_unassigned" &&
                              " · 第 " +
                                hold.pages.join("、") +
                                " 页"}
                          </li>
                        ))}
                      </ul>
                      {holdBlocks.length > 0 && (
                        <details>
                          <summary>
                            {hold.pages.length
                              ? "定位同页未归属原文"
                              : "定位本题附近的原文"}
                          </summary>
                          {holdBlocks.map((id) => (
                            <p key={id}>
                              <Button
                                variant="ghost"
                                onClick={() => locate(id)}
                              >
                                {id} · {blocks.get(id)?.raw_text.slice(0, 60)}
                              </Button>
                            </p>
                          ))}
                        </details>
                      )}
                    </section>
                  )}
                  {(!!premiseLocations.length || !!row.source_dependency_ids?.length) && (
                    <details>
                      <summary>题组原文</summary>
                      <div className="sr-controls">
                        {premiseLocations.map((id, i) => (
                          <Button
                            key={id}
                            variant="ghost"
                            onClick={() => locate(id)}
                          >
                            {i === 0 ? "定位共用题设" : "定位补充题设 · 第 " + blocks.get(id)?.page + " 页"}
                          </Button>
                        ))}
                        {row.source_dependency_ids?.map((id, index) => (
                          <Button key={id} variant="ghost" onClick={() => locate(id)}>
                            定位前置小问 {index + 1} · 第 {blocks.get(id)?.page} 页
                          </Button>
                        ))}
                      </div>
                    </details>
                  )}
                  {row.audit && !row.manual_audit_job && <p>独立复核 · {row.audit.reason}</p>}
                  <CandidateAudit
                    key={row.id}
                    jid={jid}
                    candidate={row.id}
                    revision={review.version}
                    disabled={dirty || pending || row.format_state === "waiting"}
                  />
                  {row.rationale && (
                    <p>
                      分类建议 · {row.new_category} {row.rationale}
                    </p>
                  )}
                  <Field label="题目">
                    <textarea
                      maxLength={500}
                      value={row.title}
                      onFocus={() => show(row)}
                      onChange={(e) => change({ title: e.target.value })}
                    />
                  </Field>
                  <div className="sr-controls">
                    <Button
                      variant="ghost"
                      onClick={() =>
                        locate(row.question_block_ids[0], "question")
                      }
                    >
                      定位题干
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={!row.answer_block_ids.length}
                      onClick={() => locate(row.answer_block_ids[0], "answer")}
                    >
                      定位答案
                    </Button>
                    {markedPages.length > 1 &&
                      markedPages.map((v) => (
                        <button key={v} onClick={() => v && setPage(v)}>
                          第 {v} 页
                        </button>
                      ))}
                  </div>
                  <AnswerBlocks
                    ids={row.answer_block_ids}
                    removed={Object.keys(removed).filter(
                      (id) =>
                        removed[id].draft === row.id &&
                        allowed.has(id) &&
                        !assignedIds.has(id) &&
                        !ignored.includes(id),
                    )}
                    blocks={blocks}
                    edited={
                      !!row.answer.trim() &&
                      row.answer !== source(row.answer_block_ids)
                    }
                    locate={locate}
                    toggle={(id, restore) =>
                      moveBlock(
                        restore ? row.id : "",
                        restore ? "answer" : "unassigned",
                        id,
                      )
                    }
                  />
                  {row.answer_block_ids.length ? (
                    <MarkdownEditor
                      key={row.id}
                      value={row.answer}
                      label="来源答案整理稿"
                      compact
                      minHeight="130px"
                      onChange={(v) => change({ answer: v })}
                    />
                  ) : (
                    <p className="muted">
                      {row.flags?.includes("uncertain_boundary")
                        ? "答案归属待核对，请从原文确认题干和答案范围。"
                        : "无原始答案，可直接入库或从原文分配答案块。"}
                    </p>
                  )}
                  <ReviewGaps
                    draft={row}
                    blocks={blocks}
                    available={remainingIds}
                    change={change}
                    locate={locate}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={pending || running || dirty}
                    onClick={() => void run(classify)}
                  >
                    仅复查分类和标签
                  </Button>
                  {proposal && task && (
                    <section aria-label="单题分类建议">
                      <p>
                        建议分类 ·{" "}
                        {categories.find((c) => c.id === proposal.category_id)
                          ?.name ||
                          proposal.new_category ||
                          "待判断"}{" "}
                        ·{" "}
                        {proposal.certainty === "high"
                          ? "依据充分"
                          : "建议核对"}
                      </p>
                      <p>建议标签 · {proposal.tags?.join("、") || "无"}</p>
                      <p>{proposal.rationale}</p>
                      <Button
                        disabled={
                          dirty ||
                          pending ||
                          review.version !== task.revision ||
                          !(proposal.category_id || proposal.new_category)
                        }
                        onClick={() =>
                          void run(async () => {
                            if (
                              !window.confirm(
                                "将建议分类和标签保存到这道候选题？缺少的分类会新建。原题干、答案和已入库题目保持不变。",
                              )
                            )
                              return;
                            await post(
                              "/v3/imports/" +
                                jid +
                                "/classify/" +
                                task.id +
                                "/adopt",
                            );
                            await Promise.all(
                              ["categories", "import-review", "monitor"].map(
                                (key) =>
                                  qc.invalidateQueries({ queryKey: [key] }),
                              ),
                            );
                            toast("已保存分类和标签");
                          })
                        }
                      >
                        采用分类和标签
                      </Button>
                    </section>
                  )}
                  <Field label="知识分类">
                    <select
                      value={row.category_id ?? ""}
                      onChange={(e) =>
                        change({ category_id: +e.target.value || null })
                      }
                    >
                      <option value="">未分类</option>
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  {!row.category_id &&
                    row.chapter?.trim() &&
                    row.chapter.trim().length <= 120 && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={pending}
                        onClick={() =>
                          void run(async () => {
                            const name = row.chapter!.trim();
                            const found = categories.find(
                              (c) => c.name === name,
                            );
                            const category =
                              found ||
                              (await post<{ id: number }>("/categories", {
                                name,
                              }));
                            await qc.invalidateQueries({
                              queryKey: ["categories"],
                            });
                            change({ category_id: category.id });
                          })
                        }
                      >
                        采用章节分类「{row.chapter}」
                      </Button>
                    )}
                  <Field label="标签（逗号分隔）">
                    <DelimitedInput
                      value={row.tags}
                      onChange={(tags) => change({ tags })}
                    />
                  </Field>
                  {!!row.similar_questions?.length && (
                    <fieldset className="sr-similar">
                      <legend>可能相似的已有题目</legend>
                      {row.similar_overflow && (
                        <p role="status">还有其他相似题未列出。切换入库方式为关联或添加答案后，可按标题搜索题库。</p>
                      )}
                      {row.duplicate_assessment && <p>模型判断仅供参考；旧题修改后结果可能已失效。</p>}
                      {row.similar_questions.map((q) => (
                        <div className="sr-match" key={q.id}>
                          <label>
                            <input
                              type="radio"
                              name={`similar-${row.id}`}
                              checked={
                                action.target_question_id === q.id &&
                                [
                                  "link_existing",
                                  "append_source_answer",
                                ].includes(action.action)
                              }
                              onChange={() =>
                                choice({
                                  action: "link_existing",
                                  target_question_id: q.id,
                                })
                              }
                            />
                            <span>
                              关联 #{q.id} · {q.title}
                            </span>
                          </label>
                          {row.duplicate_assessment?.comparisons.filter((c) => c.question_id === q.id).map((c) => (
                            <p key={c.question_id}>
                              模型判断：{c.relation === "same" ? "可能相同" : c.relation === "different" ? "不同题" : "无法确定"} · {c.reason}
                            </p>
                          ))}
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={(e) => openComparison(e, q.id)}
                          >
                            对照 #{q.id}
                          </Button>
                        </div>
                      ))}
                    </fieldset>
                  )}
                  {row.duplicate_id && (
                    <p role="status">
                      题库已有同名题 #{row.duplicate_id}
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={(e) =>
                          openComparison(e, row.duplicate_id ?? null)
                        }
                      >
                        对照题目条件
                      </Button>
                    </p>
                  )}
                  {action.action === "unselected" && (
                    <p role="status">题名相同不一定是同一道题，请对照后选择处理方式。</p>
                  )}
                  <Field label="入库方式">
                    <select
                      value={action.action}
                      onChange={(e) =>
                        choice({
                          ...action,
                          action: e.target.value as Decision["action"],
                        })
                      }
                    >
                      {Object.entries(labels).map(([v, l]) => (
                        <option value={v} key={v} disabled={v === "unselected"}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </Field>
                  {["link_existing", "append_source_answer"].includes(
                    action.action,
                  ) && (
                    <>
                      <Field label="按标题查找已有题目">
                        <input
                          value={questionQuery}
                          onChange={(e) => setQuestionQuery(e.target.value)}
                        />
                      </Field>
                      {query && (
                        <Field label="匹配题目">
                          <select
                            value={
                              lookup.data?.items.some(
                                (q) => q.id === action.target_question_id,
                              )
                                ? action.target_question_id || ""
                                : ""
                            }
                            onChange={(e) =>
                              choice({
                                ...action,
                                target_question_id:
                                  Number(e.target.value) || null,
                              })
                            }
                          >
                            <option value="">
                              {lookup.isFetching
                                ? "查找中…"
                                : lookup.data?.items.length
                                  ? "选择匹配题目"
                                  : "无匹配题目"}
                            </option>
                            {lookup.data?.items.map((q) => (
                              <option key={q.id} value={q.id}>
                                #{q.id} · {q.title}
                              </option>
                            ))}
                          </select>
                        </Field>
                      )}
                      <Field label="目标题目 ID">
                        <input
                          type="number"
                          min="1"
                          value={action.target_question_id ?? ""}
                          onChange={(e) =>
                            choice({
                              ...action,
                              target_question_id: +e.target.value || null,
                            })
                          }
                        />
                      </Field>
                    </>
                  )}
                  <details>
                    <summary>调整原文归属</summary>
                    <Field label="目标草稿">
                      <select
                        value={target}
                        onChange={(e) => setTarget(e.target.value)}
                      >
                        <option value="">选择草稿</option>
                        {rows.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.title}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <div className="sr-controls">
                      <Button
                        variant="secondary"
                        disabled={!target || !block || !allowed.has(block)}
                        onClick={() => moveBlock(target, "question")}
                      >
                        将选中块接到目标题干
                      </Button>
                      <Button
                        variant="secondary"
                        disabled={!target || !block || !allowed.has(block)}
                        onClick={() => moveBlock(target, "answer")}
                      >
                        将选中块移为目标答案
                      </Button>
                      <Button
                        variant="secondary"
                        disabled={!target || target === row.id}
                        onClick={merge}
                      >
                        将整题合并至目标
                      </Button>
                    </div>
                  </details>
                  <div className="sr-controls">
                    {Object.entries({
                      normalize: "整理 Markdown",
                      review: "复核答案",
                    }).map(([p, n]) => (
                      <Button
                        key={p}
                        disabled={pending || running}
                        variant="ghost"
                        onClick={() => void run(() => inspect(p))}
                      >
                        {n}
                      </Button>
                    ))}
                  </div>
                  {task?.draft === row.id &&
                    job.data?.results?.[0]?.body_md && (
                      <details open>
                        <summary>模型建议</summary>
                        <Markdown content={job.data.results[0].body_md} />
                        {task.purpose === "normalize" && (
                          <Button
                            disabled={review.version !== task.revision || dirty}
                            onClick={() =>
                              change({ answer: job.data!.results[0].body_md })
                            }
                          >
                            采用此整理稿
                          </Button>
                        )}
                      </details>
                    )}
                </div>
              ) : (
                <p className="muted">从原文选择一个题干块创建草稿。</p>
              )}
            </section>
          </div>
          <div id="review-actions" className="sr-controls sr-actions">
            <Button
              variant="secondary"
              disabled={!dirty || pending || conflict}
              onClick={() =>
                void run(async () => {
                  await save();
                  toast("复核修改已保存");
                })
              }
            >
              保存复核修改
            </Button>
            {dirty && (
              <Button
                variant="ghost"
                onClick={() => {
                  clearDraft(reviewKey);
                  setEdits(null);
                  setIgnored([]);
                  setRemoved({});
                }}
              >
                撤销未保存修改
              </Button>
            )}
            {conflict && (
              <span role="alert">
                服务器版本已改变，请撤销本地修改后重新核对。
              </span>
            )}
            <Button
              disabled={
                pending || conflict || !checked.some((k) => byId.has(k))
              }
              onClick={() => {
                const unresolved = selections.find(
                  (d) => (actions[d.id] || emptyDecision(d)).action === "unselected",
                );
                if (unresolved) {
                  show(unresolved);
                  document.getElementById("review-editor")?.scrollIntoView({ block: "nearest" });
                  toast("请先为同名题选择处理方式", true);
                  return;
                }
                setDialog(true);
              }}
            >
              确认入库（{checked.filter((k) => byId.has(k)).length}）
            </Button>
          </div>
          {review.review_effort && review.review_effort.saves > 0 && (
            <details className="sr-alternative">
              <summary>
                人工校对记录 · 保存 {review.review_effort.saves} 次
              </summary>
              <p>
                新增 {review.review_effort.drafts_added ?? 0} 题 · 移除{" "}
                {review.review_effort.drafts_removed ?? 0} 题 · 题名修改{" "}
                {review.review_effort.title_changes ?? 0} 次 · 答案修改{" "}
                {review.review_effort.answer_changes ?? 0} 次 · 原文归属变更{" "}
                {review.review_effort.blocks_reassigned ?? 0} 块次
              </p>
            </details>
          )}
        </>
      )}
      {review.version > 0 && !running && settingsPanel}
      <ImportAsContent
        jid={jid}
        filename={filename}
        documentVersion={ir.document_version}
        pending={pending}
        run={run}
      />
      {row && (
        <QuestionComparison
          questionId={comparison}
          onClose={() => setComparison(null)}
          candidate={{
            title: row.title,
            stem: row.question_block_ids
              .map((id) => blocks.get(id)?.raw_text)
              .filter((line, i) => i !== 0 || line?.trim() !== row.title.trim())
              .join("\n"),
            answer: row.answer,
            pages: [
              ...new Set(
                shape(row)
                  .map((id) => blocks.get(id)?.page)
                  .filter((p): p is number => p !== undefined),
              ),
            ],
          }}
        />
      )}
      <Modal open={dialog} onOpenChange={setDialog} title="确认所选草稿">
        <ul className="sr-confirm-counts">
          {Object.entries(labels).map(([key, label]) => {
            const count = selections.filter(
              (d) => (actions[d.id] || emptyDecision(d)).action === key,
            ).length;
            return (
              count > 0 && (
                <li key={key}>
                  {label}
                  <strong>{count} 条</strong>
                </li>
              )
            );
          })}
        </ul>
        <p>
          其余 {rows.length - selections.length} 条草稿和 {remaining.length}{" "}
          个未分配原文块保留在这里。
        </p>
        <label>
          <input
            type="checkbox"
            checked={generate}
            onChange={(e) => setGenerate(e.target.checked)}
          />{" "}
          入库后生成 AI 参考答案
        </label>

        <Button busy={pending} onClick={() => void run(confirm)}>
          确认处理所选草稿
        </Button>
      </Modal>
    </div>
  );
}
