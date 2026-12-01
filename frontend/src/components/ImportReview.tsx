import { useRecoverableChanges } from "./DraftNavigation";
import { readDraft, clearDraft } from "../lib/privateDrafts";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, patch, post } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import { errorToast, toast } from "../lib/store";
import type { Category } from "../lib/types";
import { Button, ErrorState, Field, Loading, Modal } from "./ui";
import { MarkdownEditor } from "./markdown/Editor";
import { Markdown } from "./markdown/Renderer";
import { DocumentPage, type DocumentIR } from "./DocumentPage";
import "./ImportReview.css";

type Draft = {
  id: string;
  title: string;
  question_block_ids: string[];
  answer_block_ids: string[];
  answer: string;
  category_id: number | null;
  tags: string[];
  flags?: string[];
  chapter?: string;
  duplicate_id?: number | null;
};
type Review = {
  version: number;
  document_version?: string;
  drafts: Draft[];
  unassigned: string[];
  ignored: { id: string; reason: string }[];
};
type Task = { id: number; draft?: string; revision?: number; purpose: string };
type Job = {
  status: string;
  progress_done: number;
  progress_total: number;
  error_code: string;
  results: { body_md?: string }[];
};
type Decision = {
  action:
    | "create_question"
    | "append_source_answer"
    | "link_existing"
    | "skip"
    | "defer";
  target_question_id: number | null;
};
type Props = {
  jid: number;
  filename: string;
  ir: DocumentIR;
  categories: Category[];
};
const labels: Record<Decision["action"], string> = {
  create_question: "新建题目",
  append_source_answer: "添加来源答案",
  link_existing: "仅关联已有题目",
  skip: "跳过此条",
  defer: "暂缓处理",
};
const flagLabels: Record<string, string> = {
  uncertain_boundary: "边界待核对",
  answer_mismatch: "答案可能错配",
  code_truncated: "代码不完整",
  unresolved_image: "图片待核对",
  unresolved_table: "表格待核对",
  duplicate_candidate: "可能重复",
};
const emptyDecision = (d: Draft): Decision => ({
  action: d.duplicate_id ? "append_source_answer" : "create_question",
  target_question_id: d.duplicate_id || null,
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
  budget_exceeded: "已达到预算",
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
    storageKey = `margin.import-task.${jid}`;
  const reviewKey = `review:${jid}:${ir.document_version}`;
  const [recovery] = useState(() =>
    readDraft<{ base: number; rows: Draft[]; ignored: string[] }>(reviewKey),
  );
  const [edits, setEdits] = useState<{ base: number; rows: Draft[] } | null>(
      recovery ? { base: recovery.base, rows: recovery.rows } : null,
    ),
    rows = edits?.rows || review.drafts;
  const [selected, setSelected] = useState(""),
    [block, setBlock] = useState(""),
    [page, setPage] = useState(1),
    [part, setPart] = useState<"question" | "answer">("question"),
    [zoom, setZoom] = useState(100);
  const [mode, setMode] = useState("standard"),
    [start, setStart] = useState(1),
    [end, setEnd] = useState(ir.pages.length),
    [model, setModel] = useState("");
  const [task, setTask] = useState<Task | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storageKey) || "null");
    } catch {
      return null;
    }
  });
  const [filter, setFilter] = useState(false),
    [checked, setChecked] = useState<string[]>([]),
    [actions, setActions] = useState<Record<string, Decision>>({}),
    [generate, setGenerate] = useState(false);
  const [target, setTarget] = useState(""),
    [ignored, setIgnored] = useState<string[]>(recovery?.ignored || []),
    [dialog, setDialog] = useState(false),
    [analyzeAgain, setAnalyzeAgain] = useState(false),
    [pending, setPending] = useState(false);
  const [kind, setKind] = useState("note"),
    [title, setTitle] = useState(filename),
    [created, setCreated] = useState(0);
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
      (id) => !assigned.has(id) && !ignored.includes(id),
    );
  }, [rows, allowed, ignored]);
  const config = useQuery<{
    models: { id: string; model_id: string }[];
    roles: Record<string, string>;
  }>({ queryKey: ["ai-config-import"], queryFn: () => api("/ai/config") });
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
      void qc.invalidateQueries({ queryKey: ["import-review", jid] });
    }
  }, [task, job.data?.status, qc, jid]);
  function track(next: Task) {
    setTask(next);
    sessionStorage.setItem(storageKey, JSON.stringify(next));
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
  function show(d: Draft, p: "question" | "answer" = "question") {
    setSelected(d.id);
    setPart(p);
    jump(
      (p === "question" ? d.question_block_ids : d.answer_block_ids)[0] ||
        d.question_block_ids[0],
    );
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
  function moveBlock(to: string, asQuestion = false) {
    if (!allowed.has(block) || ignored.includes(block)) return;
    const dest = byId.get(to),
      owner = rows.find((d) => shape(d).includes(block));
    if (!asQuestion && !dest) return;
    if (owner?.id === to && owner.answer_block_ids.includes(block)) return;
    if (
      owner?.question_block_ids.length === 1 &&
      owner.question_block_ids[0] === block
    ) {
      toast("题目至少需要一个题干块。合并整题可使用合并按钮。", true);
      return;
    }
    const next = rows.map((d) => {
      if (d.id !== owner?.id && d.id !== to) return d;
      const q = d.question_block_ids.filter((b) => b !== block),
        a = d.answer_block_ids.filter((b) => b !== block);
      if (d.id === to) a.push(block);
      return {
        ...d,
        question_block_ids: q,
        answer_block_ids: ordered(a),
        answer:
          d.answer === source(d.answer_block_ids)
            ? source(ordered(a))
            : d.answer,
      };
    });
    if (asQuestion) {
      const newRow: Draft = {
        id: crypto.randomUUID(),
        title: source([block]).slice(0, 500),
        answer: "",
        question_block_ids: [block],
        answer_block_ids: [],
        category_id: row?.category_id || null,
        tags: [],
      };
      next.push(newRow);
      show(newRow);
    } else setSelected(to);
    edit(next);
  }
  function merge() {
    const dest = byId.get(target);
    if (!row || !dest || dest.id === row.id) return;
    const a = ordered(dest.answer_block_ids.concat(shape(row)));
    edit(
      rows
        .filter((d) => d.id !== row.id)
        .map((d) =>
          d.id === dest.id
            ? {
                ...d,
                answer_block_ids: a,
                answer: [d.answer, row.title, row.answer]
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
  const analyze = () =>
    run(async () => {
      setAnalyzeAgain(false);
      if (start < 1 || end < start || end > ir.pages.length)
        throw new Error("请选择有效的页码范围");
      const r = await post(path + "/analyze", {
        mode,
        model_id: model || null,
        first_page: start,
        last_page: end,
        expected_revision: review.version,
      });
      track({ id: r.job_id, purpose: "extract" });
    });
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
  async function confirm() {
    const version = await save();
    const items = rows
      .filter((d) => checked.includes(d.id))
      .map((d) => ({ draft_id: d.id, ...(actions[d.id] || emptyDecision(d)) }));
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
    });
    setDialog(false);
    setChecked([]);
    await qc.invalidateQueries({ queryKey: ["import-review", jid] });
    await qc.invalidateQueries({ queryKey: ["import", String(jid)] });
    toast(`已处理 ${r.confirmed_draft_ids.length} 条草稿`);
  }
  const tones: Record<string, "question" | "answer" | "code"> = {};
  for (const id of row?.question_block_ids || []) tones[id] = "question";
  const marked =
    part === "question" ? row?.question_block_ids : row?.answer_block_ids;
  const choice = (d: Decision) => {
    if (row) setActions({ ...actions, [row.id]: d });
  };
  const filtered = rows.filter(
    (d) =>
      !filter ||
      !!d.flags?.length ||
      !d.answer_block_ids.length ||
      !!d.duplicate_id,
  );
  return (
    <div className="smart-review">
      <section className="panel sr-panel">
        <h2>智能拆题</h2>
        <div className="sr-controls">
          <Field label="提取策略">
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="fast">快速</option>
              <option value="standard">标准</option>
              <option value="precise">精细分块</option>
            </select>
          </Field>
          <Field label="提取模型">
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">
                文本角色 · {config.data?.roles.text || "尚未配置"}
              </option>
              {config.data?.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.model_id} · {m.id}
                </option>
              ))}
            </select>
          </Field>
          <Field label="起始页">
            <input
              type="number"
              min="1"
              max={ir.pages.length}
              value={start}
              onChange={(e) => setStart(+e.target.value)}
            />
          </Field>
          <Field label="结束页">
            <input
              type="number"
              min={start}
              max={ir.pages.length}
              value={end}
              onChange={(e) => setEnd(+e.target.value)}
            />
          </Field>
          <Button
            disabled={
              running || dirty || pending || !config.data?.models.length
            }
            onClick={() =>
              review.version ? setAnalyzeAgain(true) : void analyze()
            }
          >
            提交智能拆题
          </Button>
          {!review.version && (
            <Button
              variant="secondary"
              disabled={running || pending}
              onClick={() =>
                void run(async () => {
                  await post(path + "/review", {
                    document_version: ir.document_version,
                  });
                  await qc.invalidateQueries({
                    queryKey: ["import-review", jid],
                  });
                })
              }
            >
              手动分配原文
            </Button>
          )}
        </div>
        {!config.data?.models.length && (
          <p className="muted">
            可在「设置与管理」配置文本模型，或手动分配原文。
          </p>
        )}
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
                      await post(`/ai/jobs/${task.id}/${a}`);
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
      <details className="panel sr-panel">
        <summary>导入为内容草稿</summary>
        <div className="sr-controls">
          <Field label="内容类型">
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.entries({
                article: "博客",
                note: "技术笔记",
                algorithm: "算法笔记",
                interview: "面试总结",
              }).map(([v, n]) => (
                <option key={v} value={v}>
                  {n}
                </option>
              ))}
            </select>
          </Field>
          <Field label="内容标题">
            <input
              maxLength={500}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </Field>
          <Button
            disabled={!title.trim() || pending}
            onClick={() =>
              void run(async () => {
                const r = await post(path + "/content", {
                  kind,
                  title: title.trim(),
                  document_version: ir.document_version,
                });
                setCreated(r.id);
              })
            }
          >
            创建私有草稿
          </Button>
          {created > 0 && (
            <Link to={`/workspace/editor/${created}`}>打开内容草稿</Link>
          )}
        </div>
      </details>
      {review.version > 0 && (
        <>
          <div className="sr-workbench">
            <section className="panel sr-panel">
              <h2>原文</h2>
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
                    onClick={() => moveBlock("", true)}
                  >
                    以此块拆出新题
                  </Button>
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
              {review.ignored.length > 0 && (
                <details>
                  <summary>已忽略 {review.ignored.length} 块</summary>
                  <div className="sr-scroll">
                    {review.ignored.map((v) => (
                      <button key={v.id} onClick={() => jump(v.id)}>
                        {v.id} · {v.reason}
                      </button>
                    ))}
                  </div>
                </details>
              )}
            </section>
            <section className="panel sr-panel">
              <h2>识别结果 · {rows.length}</h2>
              <label>
                <input
                  type="checkbox"
                  checked={filter}
                  onChange={(e) => setFilter(e.target.checked)}
                />{" "}
                仅看待复核
              </label>
              <Button
                variant="ghost"
                onClick={() =>
                  setChecked(
                    rows
                      .filter(
                        (d) =>
                          !d.flags?.length &&
                          !d.duplicate_id &&
                          d.answer_block_ids.length,
                      )
                      .map((d) => d.id),
                  )
                }
              >
                选择正常结果
              </Button>
              <div className="sr-scroll">
                {filtered.map((d) => (
                  <div className="sr-item" key={d.id}>
                    <input
                      type="checkbox"
                      aria-label={`选择草稿 ${d.title}`}
                      checked={checked.includes(d.id)}
                      onChange={(e) =>
                        setChecked(
                          e.target.checked
                            ? [...checked, d.id]
                            : checked.filter((id) => id !== d.id),
                        )
                      }
                    />
                    <button
                      aria-pressed={draftId === d.id}
                      onClick={() => show(d)}
                    >
                      {d.title}
                      <small>
                        {[
                          ...(d.flags || []).map((f) => flagLabels[f] || f),
                          ...(!d.answer_block_ids.length ? ["无原始答案"] : []),
                        ].join(" · ")}
                      </small>
                    </button>
                  </div>
                ))}
              </div>
              {!filtered.length && (
                <p className="muted">没有符合条件的草稿。</p>
              )}
            </section>
            <section className="panel sr-panel">
              <h2>草稿审查</h2>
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
                  <Field label="题目">
                    <textarea
                      maxLength={500}
                      value={row.title}
                      onFocus={() => show(row)}
                      onChange={(e) => change({ title: e.target.value })}
                    />
                  </Field>
                  <div className="sr-controls">
                    <Button variant="ghost" onClick={() => show(row)}>
                      定位题干
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={!row.answer_block_ids.length}
                      onClick={() => show(row, "answer")}
                    >
                      定位答案
                    </Button>
                    {[
                      ...new Set(
                        (marked || []).map((id) => blocks.get(id)?.page),
                      ),
                    ].map((v) => (
                      <button key={v} onClick={() => v && setPage(v)}>
                        第 {v} 页
                      </button>
                    ))}
                  </div>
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
                      无原始答案，可直接入库或从原文分配答案块。
                    </p>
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
                    <input
                      key={row.id + "tags"}
                      defaultValue={row.tags.join("，")}
                      onBlur={(e) => {
                        const tags = e.target.value
                          .split(/[,，]/)
                          .map((v) => v.trim())
                          .filter(Boolean);
                        if (tags.join() !== row.tags.join()) change({ tags });
                      }}
                    />
                  </Field>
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
                        <option value={v} key={v}>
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
                        onClick={() => moveBlock(target)}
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
                      vision: "视觉复核",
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
          <div className="panel sr-panel sr-controls">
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
            <label>
              <input
                type="checkbox"
                checked={generate}
                onChange={(e) => setGenerate(e.target.checked)}
              />{" "}
              入库后生成 AI 参考答案
            </label>
            <Button
              disabled={
                pending || conflict || !checked.some((k) => byId.has(k))
              }
              onClick={() => setDialog(true)}
            >
              确认入库（{checked.filter((k) => byId.has(k)).length}）
            </Button>
          </div>
        </>
      )}
      <Modal open={dialog} onOpenChange={setDialog} title="确认所选草稿">
        <p>将按每条草稿的入库方式处理，未选择的草稿保留。</p>
        <Button busy={pending} onClick={() => void run(confirm)}>
          确认处理所选草稿
        </Button>
      </Modal>
      <Modal
        open={analyzeAgain}
        onOpenChange={setAnalyzeAgain}
        title="重新拆题"
      >
        <p>完成后，新结果将替换当前待复核草稿。</p>
        <Button onClick={() => void analyze()}>重新提交拆题</Button>
      </Modal>
    </div>
  );
}
