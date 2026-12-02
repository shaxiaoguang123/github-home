import { reasoningErrors } from "../lib/modelErrors";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowLeft,
  ArrowUpRight,
  BookOpenText,
  ChevronRight,
  Files,
  GitBranch,
  Plus,
} from "lucide-react";
import { ApiError, api, del, patch, post } from "../lib/api";
import { dateLabel } from "../lib/hooks";
import { clearDraft, readDraft, writeDraft } from "../lib/privateDrafts";
import { AddSource, SourceSheet } from "./ResearchSources";
import { errorToast, toast } from "../lib/store";
import {
  Badge,
  Button,
  Empty,
  ErrorState,
  Field,
  Loading,
  Modal,
  PageHead,
} from "../components/ui";
import { Markdown } from "../components/markdown/Renderer";
import {
  sourceText,
  statusText,
  type Run,
  type RunList,
  type Source,
  type Preview,
  type Finding,
  type LogRow,
  type ResearchAction,
} from "./researchTypes";
import "./Research.css";

const failureText: Record<string, string> = {
  ...reasoningErrors,
  budget_exceeded:
    "剩余预算不足以执行下一步。可整理已有发现，或继续追研并调整预算。",
  credential_unavailable: "模型凭据不可用，请在 AI 配置中检查凭据后重试。",
  http_401: "模型服务未接受凭据，请检查配置后重试。",
  http_403: "模型服务拒绝访问，请检查模型权限后重试。",
  invalid_input: "当前步骤的资料或模型配置不可用，请核对研究设置。",
  invalid_output: "模型回复的格式无法读取，可重试当前步骤。",
  invalid_result: "模型回复未通过证据校验，可核对来源后重试。",
  process_interrupted: "服务重启时任务中断，可从保留的进度继续。",
  provider_error: "未能取得模型回复，请检查模型配置和网络连接。",
  rate_limited: "模型服务已限流，请稍后重试。",
  timeout: "模型回复超时，可稍后重试当前步骤。",
};
const key = (id: number) => ["research", "run", id];
const ongoing = (s: string) => s === "queued" || s === "running";

function BriefForm({
  initial,
  onClose,
  save,
}: {
  initial: { question: string; plan: string[] };
  onClose: () => void;
  save: (question: string, plan: string[]) => Promise<void>;
}) {
  const [question, setQuestion] = useState(initial.question),
    [lines, setLines] = useState(initial.plan.join("\n")),
    [busy, setBusy] = useState(false);
  const sub = lines
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
  return (
    <form
      className="rs-form"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        setBusy(true);
        try {
          await save(question.trim(), sub.length ? sub : [question.trim()]);
          onClose();
        } catch (e) {
          errorToast(e);
        } finally {
          setBusy(false);
        }
      }}
    >
      <Field label="研究问题">
        <textarea
          required
          maxLength={360}
          rows={2}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
        />
      </Field>
      <Field label="子问题" hint="每行一个，最多五个。留空时围绕研究问题展开。">
        <textarea
          rows={4}
          value={lines}
          onChange={(e) => setLines(e.target.value)}
        />
      </Field>
      <Button
        type="submit"
        busy={busy}
        disabled={
          !question.trim() || sub.length > 5 || sub.some((s) => s.length > 360)
        }
      >
        保存研究计划
      </Button>
    </form>
  );
}

export default function Research() {
  const [params, setParams] = useSearchParams(),
    rid = Number(params.get("run")) || 0;
  const [page, setPage] = useState(0),
    [form, setForm] = useState<{ parent?: Run } | null>(null);
  const intent = useRef({ signature: "", id: "" }),
    qc = useQueryClient();
  const list = useQuery({
    queryKey: ["research", "history", page],
    queryFn: () => api<RunList>(`/research?offset=${page * 30}`),
  });
  const run = useQuery({
    queryKey: key(rid),
    queryFn: () => api<Run>("/research/" + rid),
    enabled: !!rid,
    refetchInterval: (q) =>
      ongoing(q.state.data?.status || "") ? 10000 : false,
  });
  const open = (id: number) => setParams({ run: String(id) });
  return (
    <div className="research-page">
      {rid ? (
        <>
          <Button variant="ghost" size="sm" onClick={() => setParams({})}>
            <ArrowLeft size={15} />
            研究记录
          </Button>
          {run.isLoading ? (
            <Loading />
          ) : run.isError ? (
            <ErrorState error={run.error} retry={() => void run.refetch()} />
          ) : (
            run.data && (
              <RunDetail
                key={rid}
                run={run.data}
                hosts={list.data?.official_hosts || []}
                web={!!list.data?.web_search_available}
                follow={() => setForm({ parent: run.data })}
              />
            )
          )}
        </>
      ) : (
        <>
          <PageHead
            title="研究工作台"
            actions={
              <Button onClick={() => setForm({})}>
                <Plus size={16} />
                新建研究
              </Button>
            }
          />
          {list.isLoading ? (
            <Loading />
          ) : list.isError ? (
            <ErrorState error={list.error} retry={() => void list.refetch()} />
          ) : list.data?.items.length ? (
            <section className="rs-list" aria-label="研究记录">
              {list.data.items.map((item) => (
                <button
                  className="rs-list-row"
                  key={item.id}
                  onClick={() => open(item.id)}
                >
                  <BookOpenText size={20} />
                  <span>
                    <strong>{item.question}</strong>
                    <small>
                      {dateLabel(item.updated_at, true)}
                      {item.parent_id && " · 追研"}
                    </small>
                  </span>
                  <Badge>{statusText[item.status]}</Badge>
                  <ChevronRight size={16} />
                </button>
              ))}
            </section>
          ) : (
            <Empty
              title={page ? "此页没有研究记录" : "从一个问题开始"}
              description={
                page
                  ? undefined
                  : "选择可核查的资料，整理摘录或生成带引用的研究报告。"
              }
            />
          )}
          {(page > 0 || list.data?.items.length === 30) && (
            <nav className="rs-actions" aria-label="研究记录分页">
              <Button disabled={!page} onClick={() => setPage(page - 1)}>
                上一页
              </Button>
              <Button
                disabled={(list.data?.items.length || 0) < 30}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </Button>
            </nav>
          )}
        </>
      )}
      <Modal
        open={!!form}
        onOpenChange={(v) => !v && setForm(null)}
        title={form?.parent ? "继续追研" : "新建研究"}
      >
        {form && (
          <BriefForm
            initial={{ question: "", plan: [] }}
            onClose={() => setForm(null)}
            save={async (question, plan) => {
              const body = {
                  question,
                  plan,
                  parent_id: form.parent?.id || null,
                },
                signature = JSON.stringify(body);
              if (intent.current.signature !== signature)
                intent.current = { signature, id: crypto.randomUUID() };
              const r = await post<Run>("/research", {
                ...body,
                request_key: intent.current.id,
              });
              intent.current.signature = "";
              setPage(0);
              void qc.invalidateQueries({ queryKey: ["research", "history"] });
              open(r.id);
            }}
          />
        )}
      </Modal>
    </div>
  );
}

function RunDetail({
  run,
  hosts,
  web,
  follow,
}: {
  run: Run;
  hosts: string[];
  web: boolean;
  follow: () => void;
}) {
  const base = "/research/" + run.id,
    qc = useQueryClient();
  const [editing, setEditing] = useState(false),
    [busy, setBusy] = useState(false),
    guard = useRef(false);
  const [inspect, setInspect] = useState<{ s: Source; f?: Finding } | null>(
    null,
  );
  const [preview, setPreview] = useState<Preview | null>(null);
  const [cancel, setCancel] = useState(false);
  const draftKey = "research-scope:" + run.id;
  const [preferences, setPreferences] = useState(() => {
    const initial = {
      excluded: [] as string[],
      model: "",
      calls: 8,
      budget: 100000,
    };
    const cached = readDraft<typeof initial>(draftKey);
    return cached && Array.isArray(cached.excluded)
      ? { ...initial, ...cached }
      : initial;
  });
  const { excluded, model, calls, budget } = preferences;
  const change = (values: Partial<typeof preferences>) => {
    const next = { ...preferences, ...values };
    setPreferences(next);
    writeDraft(draftKey, next);
  };
  const isDraft = run.status === "draft";
  useEffect(() => {
    if (!isDraft) clearDraft(draftKey);
  }, [draftKey, isDraft]);
  const sourceKey = (s: Source) => s.id + ":" + s.digest;
  const selected = isDraft
    ? run.sources
        .filter((s) => !excluded.includes(sourceKey(s)))
        .map((s) => s.id)
    : run.selected;
  const scope = {
    model_id: model || null,
    source_ids: selected,
    max_calls: calls,
    token_budget: budget,
  };
  const models = useQuery({
    queryKey: ["research", "models"],
    queryFn: () =>
      api<{
        models: { id: string; model_id: string; provider_id: string }[];
        roles: Record<string, string>;
      }>("/ai/config"),
    enabled: isDraft,
  });
  const act: ResearchAction = async (fn) => {
    if (guard.current) return;
    guard.current = true;
    setBusy(true);
    try {
      await fn();
      await qc.invalidateQueries({ queryKey: key(run.id) });
      void qc.invalidateQueries({ queryKey: ["research", "history"] });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setPreview(null);
        await Promise.all([
          qc.invalidateQueries({ queryKey: key(run.id) }),
          qc.invalidateQueries({ queryKey: ["research", "models"] }),
          qc.invalidateQueries({ queryKey: ["research", "history"] }),
        ]);
      }
      errorToast(e);
    } finally {
      guard.current = false;
      setBusy(false);
    }
  };
  const job = run.job,
    canPreview =
      !!selected.length &&
      selected.length <= 8 &&
      (!!model || !!models.data?.roles.text) &&
      calls >= run.plan.length + 1 &&
      calls <= 16 &&
      budget >= 256 &&
      budget <= 300000;
  const cite = (f: Finding) => {
    const s = run.sources.find((s) => s.id === f.source_id);
    if (s) setInspect({ s, f });
  };
  const actionButton = (path: string, label: string) => (
    <Button
      size="sm"
      variant="secondary"
      disabled={busy}
      onClick={() => act(() => post(base + path))}
    >
      {label}
    </Button>
  );
  return (
    <>
      <PageHead
        title={run.question}
        actions={
          <>
            <Badge>{statusText[run.status]}</Badge>
            {isDraft ? (
              <Button variant="secondary" onClick={() => setEditing(true)}>
                编辑计划
              </Button>
            ) : (
              <Button variant="secondary" onClick={follow}>
                <GitBranch size={15} />
                继续追研
              </Button>
            )}
          </>
        }
      />
      {(run.parent_id || run.children.length > 0) && (
        <nav className="rs-origin" aria-label="关联研究">
          {run.parent_id && (
            <Link to={`?run=${run.parent_id}`}>
              查看上一次研究 <ArrowUpRight size={14} />
            </Link>
          )}
          {run.children.map((id) => (
            <Link to={`?run=${id}`} key={id}>
              追研 #{id} <ArrowUpRight size={14} />
            </Link>
          ))}
        </nav>
      )}
      {run.report.markdown && (
        <section className="panel rs-panel rs-report">
          <div className="rs-heading">
            <h2>{run.report.mode === "notebook" ? "资料笔记" : "研究报告"}</h2>
            {run.note_id ? (
              <Button variant="secondary" size="sm" asChild>
                <Link to={`/workspace/editor/${run.note_id}`}>
                  打开私有笔记
                </Link>
              </Button>
            ) : (
              <Button
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    await post(base + "/save", {
                      expected_version: run.version,
                    });
                    toast("研究报告已保存为私有笔记");
                  })
                }
              >
                保存为私有笔记
              </Button>
            )}
          </div>
          {run.report.mode === "notebook" ? (
            <Markdown content={run.report.markdown} />
          ) : (
            <>
              {run.report.sections?.map((section, i) => (
                <article key={i}>
                  <h3>{section.title}</h3>
                  <p>{section.interpretation}</p>
                  <div className="rs-actions">
                    {section.finding_ids.map((id) => {
                      const f = run.report.findings?.find((f) => f.id === id);
                      return (
                        f && (
                          <button
                            className="rs-footnote"
                            key={id}
                            onClick={() => cite(f)}
                            aria-label={"定位引用 " + id}
                          >
                            〔{id}〕
                          </button>
                        )
                      );
                    })}
                  </div>
                </article>
              ))}
              {!!run.report.findings?.length && (
                <details
                  className="rs-detail"
                  open={!run.report.sections?.length}
                >
                  <summary>
                    可核查的依据（{run.report.findings.length}）
                  </summary>
                  {run.report.findings.map((f) => (
                    <article key={f.id}>
                      <p>{f.statement}</p>
                      <blockquote>{f.quote}</blockquote>
                      <Button size="sm" variant="ghost" onClick={() => cite(f)}>
                        核对 {f.id} 原文
                      </Button>
                    </article>
                  ))}
                </details>
              )}
              {!!run.report.gaps?.length && (
                <aside className="rs-gaps">
                  <h3>待核实</h3>
                  <ul>
                    {run.report.gaps.map((g, i) => (
                      <li key={i}>{g}</li>
                    ))}
                  </ul>
                </aside>
              )}
            </>
          )}
        </section>
      )}
      {(run.plan.length !== 1 || run.plan[0] !== run.question) && (
        <section className="panel rs-panel">
          <h2>研究计划</h2>
          <ol className="rs-plan">
            {run.plan.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ol>
        </section>
      )}
      {job && (
        <section className="panel rs-panel" aria-label="任务进度">
          <div className="rs-heading">
            <h2>任务进度</h2>
            <span role="status">
              {job.status === "completed"
                ? "全部步骤已完成"
                : statusText[job.status]}
            </span>
          </div>
          <progress
            aria-label="已完成步骤"
            max={job.progress_total}
            value={job.progress_done}
          />
          <p className="rs-meta">
            {job.progress_done}/{job.progress_total} 步 · {job.calls}/
            {job.max_calls} 次调用 ·{" "}
            {job.tokens === null
              ? "用量待回报"
              : "已回报 " + job.tokens.toLocaleString() + " tokens"}{" "}
            · 预算 {job.token_budget.toLocaleString()} tokens · {job.model}
          </p>
          {job.error_code && (
            <p className="form-error">
              {failureText[job.error_code] ||
                `模型服务返回 ${job.error_code}。`}
            </p>
          )}
          <div className="rs-actions">
            {ongoing(job.status) && actionButton("/control/pause", "暂停任务")}
            {["paused", "interrupted"].includes(job.status) &&
              !run.report.markdown &&
              actionButton("/control/resume", "继续任务")}
            {job.status === "failed" &&
              !run.report.markdown &&
              actionButton("/control/retry", "重试当前步骤")}
            {["running", "queued", "paused", "interrupted", "failed"].includes(
              job.status,
            ) &&
              !run.report.markdown && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => setCancel(true)}
                >
                  取消任务
                </Button>
              )}
            {!run.report.markdown &&
              job.progress_done > 0 &&
              [
                "failed",
                "interrupted",
                "cancelled",
                "budget_exceeded",
              ].includes(job.status) && (
                <Button
                  size="sm"
                  onClick={() =>
                    act(() =>
                      post(base + "/partial", {
                        expected_version: run.version,
                      }),
                    )
                  }
                >
                  整理已核验的发现
                </Button>
              )}
          </div>
        </section>
      )}
      <div className={isDraft ? "rs-grid" : ""}>
        <section className="panel rs-panel">
          <div className="rs-heading">
            <h2>来源资料</h2>
            <span className="rs-meta">{selected.length} 份已选</span>
          </div>
          {isDraft && (
            <AddSource
              base={base}
              hosts={hosts}
              web={web}
              act={act}
              busy={busy}
            />
          )}
          <ul className="rs-sources">
            {run.sources.map((s) => (
              <li key={s.id}>
                {isDraft && (
                  <input
                    type="checkbox"
                    aria-label={"采用 " + s.title}
                    checked={selected.includes(s.id)}
                    onChange={() =>
                      change({
                        excluded: selected.includes(s.id)
                          ? [...excluded, sourceKey(s)]
                          : excluded.filter((id) => id !== sourceKey(s)),
                      })
                    }
                  />
                )}
                <button className="rs-source" onClick={() => setInspect({ s })}>
                  <strong>{s.title}</strong>
                  <small>
                    {sourceText[s.kind] || s.kind} · {Array.from(s.body).length}{" "}
                    字
                    {!isDraft &&
                      !selected.includes(s.id) &&
                      " · 未纳入本次研究"}
                  </small>
                </button>
                {isDraft && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    aria-label={"移除 " + s.title}
                    onClick={() => act(() => del(base + "/sources/" + s.id))}
                  >
                    移除
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {!run.sources.length && <p className="rs-meta">还没有来源资料。</p>}
        </section>
        {isDraft && (
          <section className="panel rs-panel">
            <h2>研究方式</h2>
            <Button
              variant="secondary"
              disabled={!selected.length || selected.length > 8 || busy}
              onClick={() =>
                act(async () => {
                  await post(base + "/notebook", {
                    version: run.version,
                    source_ids: selected,
                  });
                  toast("已保存本地资料笔记");
                })
              }
            >
              <Files size={15} />
              仅保存资料笔记
            </Button>
            <hr />
            <h3>模型研究</h3>
            <div className="rs-form">
              <Field label="研究模型">
                <select
                  value={model}
                  onChange={(e) => change({ model: e.target.value })}
                >
                  <option value="">
                    {models.data?.roles.text
                      ? "使用文本角色"
                      : "选择已配置模型"}
                  </option>
                  {models.data?.models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.model_id} · {m.provider_id}
                    </option>
                  ))}
                </select>
              </Field>
              {models.isError && (
                <ErrorState
                  error={models.error}
                  retry={() => void models.refetch()}
                />
              )}
              {models.isSuccess && !models.data?.models.length && (
                <Link to="/workspace/models">
                  添加研究模型
                </Link>
              )}
              <div className="rs-budgets">
                <Field label="调用次数上限">
                  <input
                    type="number"
                    min={run.plan.length + 1}
                    max={16}
                    value={calls || ""}
                    onChange={(e) => change({ calls: Number(e.target.value) })}
                  />
                </Field>
                <Field label="Token 预算">
                  <input
                    type="number"
                    min={256}
                    max={300000}
                    value={budget || ""}
                    onChange={(e) => change({ budget: Number(e.target.value) })}
                  />
                </Field>
              </div>
              {selected.length > 8 && (
                <p className="form-error">
                  每次最多采用 8 份来源，请取消部分选项。
                </p>
              )}
              <Button
                disabled={busy || !canPreview}
                onClick={() =>
                  act(async () =>
                    setPreview(await post<Preview>(base + "/preview", scope)),
                  )
                }
              >
                预览发送范围
              </Button>
            </div>
          </section>
        )}
      </div>
      <Events rid={run.id} status={run.status} version={run.version} />
      <Modal open={editing} onOpenChange={setEditing} title="编辑研究计划">
        {editing && (
          <BriefForm
            initial={run}
            onClose={() => setEditing(false)}
            save={async (question, plan) => {
              await patch(base, { version: run.version, question, plan });
              void qc.invalidateQueries({ queryKey: ["research", "history"] });
              await qc.invalidateQueries({ queryKey: key(run.id) });
            }}
          />
        )}
      </Modal>
      <Modal
        open={!!preview}
        onOpenChange={(v) => !v && setPreview(null)}
        title="确认发送范围"
        wide
      >
        {preview && (
          <>
            <p>
              以下问题、子问题与 {preview.source_count} 份摘录将发送到{" "}
              <strong>{preview.model}</strong>，共{" "}
              {preview.characters.toLocaleString()} 字摘录。
            </p>
            <p className="rs-meta">
              {preview.provider} · {preview.endpoint} · 最多 {preview.max_calls}{" "}
              次调用 · {preview.token_budget.toLocaleString()} tokens
            </p>
            <h3>{preview.question}</h3>
            {(preview.plan.length !== 1 ||
              preview.plan[0] !== preview.question) && (
              <ol className="rs-plan" aria-label="子问题">
                {preview.plan.map((p, i) => (
                  <li key={i}>{p}</li>
                ))}
              </ol>
            )}
            {preview.sources.map((s) => (
              <details key={s.id}>
                <summary>{s.title}</summary>
                <pre className="rs-quote">{s.text}</pre>
              </details>
            ))}
            <div className="modal-actions">
              <Button variant="secondary" onClick={() => setPreview(null)}>
                返回选择
              </Button>
              <Button
                busy={busy}
                onClick={() =>
                  act(async () => {
                    await post(base + "/start", {
                      ...scope,
                      approved_hash: preview.approved_hash,
                    });
                    setPreview(null);
                    toast("研究已加入队列");
                  })
                }
              >
                确认发送并开始
              </Button>
            </div>
          </>
        )}
      </Modal>
      <Modal open={cancel} onOpenChange={setCancel} title="取消研究任务？">
        <p>已提交的模型请求可能产生用量。完成的步骤与证据将保留。</p>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setCancel(false)}>
            返回
          </Button>
          <Button
            variant="danger"
            onClick={() =>
              act(async () => {
                await post(base + "/control/cancel");
                setCancel(false);
              })
            }
          >
            确认取消
          </Button>
        </div>
      </Modal>
      <SourceSheet view={inspect} close={() => setInspect(null)} />
    </>
  );
}

const eventText: Record<string, string> = {
  "plan.created": "已建立计划",
  "plan.updated": "已更新问题",
  "source.added": "已固定来源",
  "source.removed": "已移除来源",
  "search.completed": "检索完成",
  "run.queued": "任务已排队",
  "run.running": "任务已领取",
  "run.paused": "已暂停",
  "run.interrupted": "执行中断",
  "run.failed": "步骤失败",
  "run.cancelled": "已取消",
  "run.budget_exceeded": "达到预算上限",
  "evidence.verified": "已核验引文",
  "report.verified": "已核对报告引文",
  "report.partial": "已保留部分结果",
  "report.saved": "已保存笔记",
  "model.started": "已发送模型请求",
  "model.failed": "模型请求失败",
  "step.completed": "已完成步骤",
  "budget.exhausted": "剩余预算不足",
  "run.completed": "研究已完成",
};
function Events({
  rid,
  status,
  version,
}: {
  rid: number;
  status: string;
  version: number;
}) {
  const qc = useQueryClient(),
    [rows, setRows] = useState<LogRow[]>([]),
    [connection, setConnection] = useState("");
  useEffect(() => {
    let alive = true,
      stream: EventSource | undefined,
      cursor = 0;
    const controller = new AbortController();
    const append = (batch: LogRow[]) => {
      if (!alive || !batch.length) return;
      const fresh = batch.filter((row) => row.id > cursor);
      if (!fresh.length) return;
      cursor = fresh[fresh.length - 1].id;
      setRows((prev) => [...prev, ...fresh].slice(-128));
    };
    setRows([]);
    void (async () => {
      try {
        let n = 128;
        while (alive && n === 128) {
          const h = await api<{ items: LogRow[] }>(
            `/research/${rid}/history?after=${cursor}`,
            { signal: controller.signal },
          );
          if (!alive) return;
          n = h.items.length;
          append(h.items);
        }
        if (!ongoing(status) || !alive) {
          setConnection("");
          return;
        }
        stream = new EventSource(`/api/research/${rid}/events?after=${cursor}`);
        stream.onopen = () => {
          if (alive) setConnection("实时更新");
        };
        stream.onerror = () => {
          if (alive) setConnection("正在重连");
        };
        stream.addEventListener("research", (e) => {
          if (!alive) return;
          try {
            const row = JSON.parse((e as MessageEvent<string>).data) as LogRow;
            append([row]);
            void qc.invalidateQueries({ queryKey: key(rid) });
          } catch {
            setConnection("记录格式无效");
          }
        });
      } catch {
        if (alive) setConnection("暂时无法取得记录");
      }
    })();
    return () => {
      alive = false;
      controller.abort();
      stream?.close();
    };
  }, [rid, status, version, qc]);
  return (
    <details className="panel rs-panel rs-log">
      <summary>执行记录 {connection && <small>{connection}</small>}</summary>
      <ol>
        {rows.map((r) => (
          <li key={r.id}>
            <time>{dateLabel(r.created_at, true)}</time>
            <span>{eventText[r.kind] || r.kind}</span>
            {typeof r.details.step === "number" && (
              <small>第 {r.details.step} 步</small>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}
