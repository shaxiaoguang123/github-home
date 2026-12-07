import { useRecoverableChanges } from "./DraftNavigation";
import { clearDraft, readDraft } from "../lib/privateDrafts";
import { useEffect, useState, useId } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, download, patch, post } from "../lib/api";
import { dateLabel } from "../lib/hooks";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState, Loading, Tabs, tabPanel } from "./ui";
import { Markdown, MarkdownEditor } from "./markdown/Deferred";
import { QuestionSources } from "./QuestionSources";
import "./AnswerLibrary.css";

const labels = {
  source: "参考答案",
  ai: "AI 答案",
  project: "项目答案",
  personal: "我的答案",
};
type Kind = keyof typeof labels;
interface Revision {
  id: number;
  revision_number: number;
  body_md: string;
  oral_md: string;
  explanation_md: string;
  pitfalls_md: string;
  followups: (
    | string
    | { question?: string; answer?: string; answer_md?: string }
  )[];
  provenance: {
    document_id?: number | string;
    import_job_id?: number;
    job_id?: number;
    document_version?: string;
    block_ids?: string[];
    answer_block_ids?: string[];
    raw_text?: string;
    raw_answer?: string;
    evidence_ids?: number[];
  };
  created_at: string;
}
interface Entry {
  id: number;
  answer_type: Kind;
  label: string;
  current_revision: number;
  stars: number;
  project_ids: number[];
  project_id?: number;
  preferred: boolean;
  locked: boolean;
  status: string;
  visibility: string;
  current: Revision;
}
interface Reflection {
  id: number;
  body_md: string;
  created_at: string;
  incorporated_into_revision_id: number | null;
}
interface Library {
  entries: Entry[];
  reflections: Reflection[];
}
interface Job {
  id: number;
  kind: string;
  status: string;
  error_code?: string;
}
interface Suggestion {
  id: number;
  status: string;
  created_at: string;
  entry_id: number | null;
  expected_revision: number | null;
  body_md: string | null;
}
const statusText: Record<string, string> = {
  queued: "等待中",
  running: "生成中",
  completed: "已完成",
  failed: "失败",
  interrupted: "已中断",
  cancelled: "已取消",
  paused: "已暂停",
  budget_exceeded: "已达到预算",
};

export function AnswerLibrary({
  questionId,
  practiceId,
  projectId,
  reviewSources,
}: {
  questionId: number;
  practiceId?: number;
  projectId?: number;
  reviewSources?: boolean;
}) {
  const panelGroup = "library-" + useId();
  const base = "/answers/" + questionId;
  const library = useQuery({
    queryKey: ["answer-library", questionId],
    queryFn: () => api<Library>(base),
  });
  const client = useQueryClient();
  const [suggestionOffset, setSuggestionOffset] = useState(0);
  const suggestions = useQuery({
    queryKey: ["personal-suggestions", questionId, suggestionOffset],
    queryFn: () =>
      api<{ item: Suggestion | null; has_more: boolean }>(
        base + "/suggestions?offset=" + suggestionOffset,
      ),
    refetchOnMount: "always",
    refetchOnWindowFocus: "always",
    refetchInterval: (q) =>
      ["queued", "running"].includes(q.state.data?.item?.status || "")
        ? 1500
        : false,
  });
  const suggestion = suggestions.data?.item;
  async function refreshSuggestions() {
    setSuggestionOffset(0);
    await client.invalidateQueries({
      queryKey: ["personal-suggestions", questionId],
    });
  }
  const entries = library.data?.entries || [];
  type Edit = {
    label?: string;
    projects?: number[];
    entryId?: number;
    revision: number;
    body: string;
  };
  const draftKey = "answer-edit:" + questionId;
  const [recovered] = useState(() =>
    readDraft<{ type: Kind; edit: Edit }>(draftKey),
  );
  const [type, setType] = useState<Kind | null>(recovered?.type || null),
    [selected, setSelected] = useState<number | null>(
      recovered?.edit.entryId || null,
    ),
    [edit, setEdit] = useState<Edit | null>(recovered?.edit || null),
    [busy, setBusy] = useState(false),
    [showHistory, setHistory] = useState(false),
    [version, setVersion] = useState(0),
    [reflection, setReflection] = useState(""),
    [picked, setPicked] = useState<number[]>([]),
    [jobId, setJobId] = useState<number | null>(null),
    [modelId, setModelId] = useState(""),
    [promptId, setPromptId] = useState(0),
    [depth, setDepth] = useState("standard"),
    [targetProject, setTargetProject] = useState(projectId || 0);
  const defaultEntry =
    entries.find(
      (e) =>
        e.answer_type === "project" &&
        projectId !== undefined &&
        e.project_ids.includes(projectId) &&
        e.status === "approved",
    ) ||
    entries.find((e) => e.preferred && e.status !== "archived") ||
    ["personal", "ai", "source"]
      .map((t) =>
        entries.find((e) => e.answer_type === t && e.status === "approved"),
      )
      .find(Boolean) ||
    entries[0];
  const activeType =
    type ||
    (projectId && defaultEntry?.answer_type === "project"
      ? "project"
      : "source");
  useRecoverableChanges(
    draftKey,
    edit ? { type: activeType, edit } : null,
    busy,
  );
  useEffect(() => {
    if (!edit) clearDraft(draftKey);
  }, [edit, draftKey]);
  const group =
    activeType === "project" ? "project_grounding" : "knowledge_enrichment";
  const generating = activeType !== "personal";
  const profiles = useQuery({
    queryKey: ["ai-generation-models"],
    queryFn: () =>
      api<{ models: { id: string; model_id: string; provider_id: string }[] }>(
        "/ai/config",
      ),
    enabled: generating,
  });
  const prompts = useQuery({
    queryKey: ["generation-prompts", group],
    queryFn: () =>
      api<{ versions: { id: number; version: number }[] }>(
        "/ai/prompts/" + group,
      ),
    enabled: generating,
  });
  const candidates = entries.filter(
    (e) =>
      e.answer_type === activeType ||
      (activeType === "source" && e.answer_type === "ai"),
  );
  const entry =
    candidates.find((e) => e.id === (edit?.entryId || selected)) ||
    (activeType === "source"
      ? candidates.find((e) => e.preferred)
      : undefined) ||
    (projectId
      ? candidates.find((e) => e.project_ids.includes(projectId))
      : undefined) ||
    candidates.find((e) => e.status !== "archived") ||
    candidates[0];
  const endpoint = base + "/entries/" + entry?.id;
  const versions = useQuery({
    queryKey: [
      "answer-history",
      questionId,
      entry?.id,
      entry?.current_revision,
    ],
    queryFn: () => api<Revision[]>(endpoint + "/history"),
    enabled: !!entry && showHistory,
  });
  const old = versions.data?.find((r) => r.id === version);
  const job = useQuery({
    queryKey: ["answer-job", jobId],
    queryFn: () => api<Job>("/ai/jobs/" + jobId),
    enabled: !!jobId && jobId !== suggestion?.id,
    refetchInterval: (q) =>
      !q.state.data || ["queued", "running"].includes(q.state.data.status)
        ? 1500
        : false,
  });
  const { refetch } = library;
  useEffect(() => {
    if (job.data?.status === "completed") void refetch();
  }, [job.data?.status, refetch]);
  const projects = useQuery({
    queryKey: ["answer-project-options"],
    queryFn: () =>
      api<{ items: { id: number; title: string }[] }>(
        "/content?kind=project&page_size=200",
      ),
    enabled: activeType === "project",
  });
  const source = entry?.current.provenance;
  const sourceJob =
    source?.import_job_id ||
    source?.job_id ||
    Number(String(source?.document_id || "").replace(/^import-/, ""));
  const sourceBlocks = source?.answer_block_ids || source?.block_ids || [];
  const [sourceBlock, setSourceBlock] = useState("");
  const reset = () => {
    setEdit(null);
    setHistory(false);
    setVersion(0);
    setSourceBlock("");
  };
  async function act(fn: () => Promise<void>) {
    setBusy(true);
    try {
      await fn();
      await refetch();
      if (reviewSources)
        await client.invalidateQueries({ queryKey: ["candidate-audit"] });
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  function pref(values: Record<string, unknown>) {
    return act(async () => {
      await patch(endpoint, {
        expected_revision: entry?.current_revision,
        ...values,
      });
    });
  }
  async function generate(kind: string) {
    await act(async () => {
      const result = await post<{ job_ids: number[] }>("/v2/generate", {
        question_ids: [questionId],
        kind,
        depth,
        ...(modelId && kind !== "personal_suggestion"
          ? { model_id: modelId }
          : {}),
        ...(kind !== "personal_suggestion" &&
        prompts.data?.versions?.some((v) => v.id === promptId)
          ? { prompt_version_id: promptId }
          : {}),
        ...(kind === "project" ? { project_id: targetProject } : {}),
        ...(kind === "personal_suggestion" ? { reflection_ids: picked } : {}),
        ...(entry &&
        entry.answer_type === activeType &&
        !entry.locked &&
        (kind === "personal_suggestion" || entry.status === "draft")
          ? { entry_id: entry.id }
          : {}),
      });
      setJobId(result.job_ids[0]);
      if (kind === "personal_suggestion") await refreshSuggestions();
      toast("任务已加入队列");
    });
  }
  function decideSuggestion(id: number, decision: "accept" | "reject") {
    return act(async () => {
      const result = await post<{ answer_entry_id?: number }>(
        base + "/suggestions/" + id + "/" + decision,
      );
      if (decision === "accept") {
        setPicked([]);
        setType("personal");
        setSelected(result.answer_entry_id ?? null);
        toast("已保存个人答案新版本");
      }
      if (jobId === id) setJobId(null);
      await refreshSuggestions();
    });
  }
  if (library.isLoading) return <Loading />;
  if (library.isError) return <ErrorState error={library.error} />;
  return (
    <section className="answer-library" aria-label="答案库">
      <QuestionSources
        key={questionId}
        questionId={questionId}
        reviewSources={reviewSources}
      />
      <Tabs
        group={panelGroup}
        value={activeType}
        onChange={(v) => {
          if (edit && !window.confirm("切换会放弃未保存的答案，确定切换？"))
            return;
          reset();
          setType(v as Kind);
          setSelected(null);
        }}
        items={Object.entries({
          source: labels.source,
          personal: labels.personal,
          project: labels.project,
        }).map(([value, label]) => ({
          value,
          label,
        }))}
      />
      <div className="answer-type-panel" {...tabPanel(panelGroup, activeType)}>
        {candidates.length > 1 && (
          <label>
            选择答案{" "}
            <select
              value={entry?.id}
              onChange={(e) => {
                if (
                  edit &&
                  !window.confirm("切换会放弃未保存的答案，确定切换？")
                )
                  return;
                reset();
                setSelected(Number(e.target.value));
              }}
            >
              {candidates.map((x) => (
                <option key={x.id} value={x.id}>
                  {"★".repeat(x.stars)} {x.label} · #{x.id}
                </option>
              ))}
            </select>
          </label>
        )}
        {entry ? (
          <>
            {activeType === "source" && candidates.length > 1 && (
              <details>
                <summary>对照其他参考答案</summary>
                {candidates
                  .filter((x) => x.id !== entry.id)
                  .map((x) => (
                    <section key={x.id}>
                      <h3>
                        {x.label} · v{x.current_revision}
                      </h3>
                      <Markdown content={x.current.body_md} />
                    </section>
                  ))}
              </details>
            )}
            <p className="muted">
              {entry.label} · v{entry.current_revision} ·{" "}
              {entry.status === "approved"
                ? "已确认"
                : entry.status === "archived"
                  ? "已归档"
                  : "草稿"}
              {entry.locked ? " · 已锁定" : ""}
              {entry.preferred ? " · 首选" : ""}
              {entry.visibility === "public" ? " · 可公开显示" : ""}
            </p>
            {activeType !== "source" && (
              <div aria-label="答案星级">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    type="button"
                    key={n}
                    style={{ fontSize: 24, padding: 6, color: "var(--accent)" }}
                    disabled={busy}
                    aria-label={n + " 星"}
                    aria-pressed={entry.stars >= n}
                    onClick={() => pref({ stars: entry.stars === n ? 0 : n })}
                  >
                    {entry.stars >= n ? "★" : "☆"}
                  </button>
                ))}
              </div>
            )}
            {activeType === "project" && (
              <details>
                <summary>关联项目</summary>
                {projects.data?.items.map((p) => (
                  <label key={p.id} style={{ display: "block" }}>
                    <input
                      type="checkbox"
                      disabled={busy || entry.project_id === p.id}
                      checked={entry.project_ids.includes(p.id)}
                      onChange={(e) =>
                        pref({
                          project_ids: e.target.checked
                            ? [...entry.project_ids, p.id]
                            : entry.project_ids.filter((id) => id !== p.id),
                        })
                      }
                    />
                    {p.title}
                  </label>
                ))}
              </details>
            )}
            <Markdown content={entry.current.body_md} />
            {[
              ["口述版", entry.current.oral_md],
              ["原理", entry.current.explanation_md],
              ["易错点", entry.current.pitfalls_md],
            ].map(
              ([title, body]) =>
                body && (
                  <details key={title}>
                    <summary>{title}</summary>
                    <Markdown content={body} />
                  </details>
                ),
            )}
            {entry.current.followups.map((node, i) => (
              <details key={i}>
                <summary>追问 {i + 1}</summary>
                {typeof node === "string" ? (
                  <Markdown content={node} />
                ) : (
                  <>
                    <Markdown content={node.question || ""} />
                    {(node.answer || node.answer_md) && (
                      <details>
                        <summary>查看回答</summary>
                        <Markdown content={node.answer || node.answer_md} />
                      </details>
                    )}
                  </>
                )}
              </details>
            ))}
            {!!sourceJob && !!source?.document_version && (
              <div className="answer-actions">
                {sourceBlocks.length > 1 && (
                  <select
                    aria-label="来源文字块"
                    value={sourceBlock || sourceBlocks[0]}
                    onChange={(e) => setSourceBlock(e.target.value)}
                  >
                    {sourceBlocks.map((b) => (
                      <option key={b}>{b}</option>
                    ))}
                  </select>
                )}
                <Link
                  to={`/workspace/import/${sourceJob}?version=${encodeURIComponent(source.document_version)}&question=${questionId}&block=${encodeURIComponent(sourceBlock || sourceBlocks[0] || "")}`}
                >
                  查看原文位置
                </Link>
              </div>
            )}
            {(source?.raw_text || source?.raw_answer) && (
              <details>
                <summary>原始提取文本</summary>
                <pre>{source.raw_text || source.raw_answer}</pre>
              </details>
            )}
            {!!entry.project_id &&
              source?.evidence_ids?.map((id) => (
                <a
                  key={id}
                  href={`/api/v2/projects/${entry.project_id}/evidence/${id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  证据 #{id}{" "}
                </a>
              ))}
            <div className="answer-actions">
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || entry.locked}
                onClick={() =>
                  setEdit({
                    entryId: entry.id,
                    revision: entry.current_revision,
                    body: entry.current.body_md,
                  })
                }
              >
                编辑答案
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setHistory(!showHistory)}
              >
                版本历史
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => pref({ locked: !entry.locked })}
              >
                {entry.locked ? "解锁" : "锁定"}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy || entry.status === "archived"}
                onClick={() => pref({ preferred: !entry.preferred })}
              >
                {entry.preferred ? "取消首选" : "设为首选"}
              </Button>
              {entry.status === "draft" && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => pref({ status: "approved" })}
                >
                  确认答案
                </Button>
              )}
              {entry.status === "approved" &&
                entry.answer_type !== "project" && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    onClick={() =>
                      pref({
                        visibility:
                          entry.visibility === "public" ? "private" : "public",
                      })
                    }
                  >
                    {entry.visibility === "public"
                      ? "撤下公开答案"
                      : "选作公开答案"}
                  </Button>
                )}
            </div>
            {showHistory && (
              <div>
                {versions.isError ? (
                  <ErrorState error={versions.error} />
                ) : (
                  <label>
                    与当前版比较{" "}
                    <select
                      value={version}
                      onChange={(e) => setVersion(Number(e.target.value))}
                    >
                      <option value="0">选择历史版本</option>
                      {versions.data?.map((v) => (
                        <option key={v.id} value={v.id}>
                          v{v.revision_number} ·{" "}
                          {new Date(v.created_at).toLocaleString()}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {old && (
                  <>
                    <Markdown content={old.body_md} />
                    <Button
                      size="sm"
                      disabled={
                        busy || entry.locked || old.id === entry.current.id
                      }
                      onClick={() =>
                        act(async () => {
                          await post(endpoint + "/restore", {
                            expected_revision: entry.current_revision,
                            revision_id: old.id,
                          });
                          reset();
                        })
                      }
                    >
                      恢复为新版本
                    </Button>
                  </>
                )}
              </div>
            )}
          </>
        ) : (
          <p className="muted">还没有{labels[activeType]}。</p>
        )}
        {!edit && (
          <Button
            size="sm"
            onClick={() =>
              setEdit({
                revision: 0,
                body: "",
                label: labels[activeType],
                projects:
                  activeType === "project" && targetProject
                    ? [targetProject]
                    : [],
              })
            }
          >
            {activeType === "personal" && !entry
              ? "撰写我的答案"
              : "新建" + labels[activeType]}
          </Button>
        )}
        {edit && (
          <div>
            {!edit.entryId && (
              <>
                <label>
                  答案名称
                  <input
                    maxLength={200}
                    value={edit.label}
                    onChange={(e) =>
                      setEdit({ ...edit, label: e.target.value })
                    }
                  />
                </label>
                {activeType === "project" && (
                  <fieldset>
                    <legend>关联项目</legend>
                    {projects.data?.items.map((p) => (
                      <label key={p.id}>
                        <input
                          type="checkbox"
                          checked={edit.projects?.includes(p.id)}
                          onChange={(e) =>
                            setEdit({
                              ...edit,
                              projects: e.target.checked
                                ? [...(edit.projects || []), p.id]
                                : edit.projects?.filter((id) => id !== p.id),
                            })
                          }
                        />
                        {p.title}
                      </label>
                    ))}
                  </fieldset>
                )}
              </>
            )}
            <MarkdownEditor
              value={edit.body}
              onChange={(body) => setEdit({ ...edit, body })}
              compact
              minHeight="140px"
              label="编辑答案正文"
            />
            <div className="answer-actions">
              <Button
                busy={busy}
                disabled={!edit.body.trim()}
                onClick={() =>
                  act(async () => {
                    if (edit.entryId)
                      await post(
                        base + "/entries/" + edit.entryId + "/revisions",
                        {
                          expected_revision: edit.revision,
                          body_md: edit.body,
                        },
                      );
                    else {
                      const saved = await post<{ id: number }>(
                        "/v3/answers/" + questionId,
                        {
                          kind: activeType,
                          label: edit.label,
                          body_md: edit.body,
                          project_ids: edit.projects,
                        },
                      );
                      setSelected(saved.id);
                    }
                    setEdit(null);
                  })
                }
              >
                保存新版本
              </Button>
              <Button variant="ghost" onClick={() => setEdit(null)}>
                取消编辑
              </Button>
            </div>
          </div>
        )}
        {activeType === "project" && (
          <label>
            生成答案所用项目{" "}
            <select
              value={targetProject}
              onChange={(e) => setTargetProject(Number(e.target.value))}
            >
              <option value={0}>选择项目</option>
              {projects.data?.items?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </label>
        )}
        {generating && (
          <div className="answer-actions">
            <details>
              <summary>生成选项</summary>
              <label>
                生成模型{" "}
                <select
                  value={modelId}
                  onChange={(e) => setModelId(e.target.value)}
                >
                  <option value="">使用角色绑定</option>
                  {profiles.data?.models?.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.model_id} · {m.provider_id}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                提示词版本{" "}
                <select
                  value={
                    prompts.data?.versions?.some((v) => v.id === promptId)
                      ? promptId
                      : 0
                  }
                  onChange={(e) => setPromptId(Number(e.target.value))}
                >
                  <option value={0}>当前发布版本</option>
                  {prompts.data?.versions?.map((v) => (
                    <option key={v.id} value={v.id}>
                      v{v.version}
                    </option>
                  ))}
                </select>
              </label>
              <select
                aria-label="口述深度"
                value={depth}
                onChange={(e) => setDepth(e.target.value)}
              >
                <option value="brief">简短口述</option>
                <option value="standard">标准口述</option>
                <option value="deep">深入讲解</option>
              </select>
            </details>
            <Button
              size="sm"
              disabled={busy || (activeType === "project" && !targetProject)}
              onClick={() =>
                generate(activeType === "source" ? "ai" : activeType)
              }
            >
              生成{labels[activeType]}
            </Button>
          </div>
        )}
      </div>
      <details className="answer-reflections">
        <summary>学习感悟（{library.data?.reflections?.length || 0}）</summary>
        <textarea
          aria-label="本次学习感悟"
          value={reflection}
          onChange={(e) => setReflection(e.target.value)}
          rows={3}
        />
        <Button
          size="sm"
          disabled={busy || !reflection.trim()}
          onClick={() =>
            act(async () => {
              await post(base + "/reflections", {
                body_md: reflection,
                practice_session_id: practiceId,
                referenced_answer_revision_id: entry?.current.id,
              });
              setReflection("");
            })
          }
        >
          保存感悟
        </Button>
        {library.data?.reflections?.map((r) => (
          <label key={r.id} className="answer-reflection">
            <input
              type="checkbox"
              disabled={!!r.incorporated_into_revision_id}
              checked={picked.includes(r.id)}
              onChange={(e) =>
                setPicked(
                  e.target.checked
                    ? [...picked, r.id]
                    : picked.filter((i) => i !== r.id),
                )
              }
            />
            <span>
              {r.body_md}
              <small>
                {new Date(r.created_at).toLocaleString()}
                {r.incorporated_into_revision_id ? " · 已采纳" : ""}
              </small>
            </span>
          </label>
        ))}
        {activeType === "personal" && (
          <Button
            variant="secondary"
            size="sm"
            disabled={busy || !picked.length || entry?.locked}
            onClick={() => generate("personal_suggestion")}
          >
            根据所选感悟整理建议
          </Button>
        )}
      </details>
      {jobId &&
        jobId !== suggestion?.id &&
        (job.data?.kind !== "personal_suggestion" ||
          job.data?.status !== "completed") && (
          <div role="status">
            任务 #{jobId} ·{" "}
            {statusText[job.data?.status || "queued"] || job.data?.status}{" "}
            {job.data?.error_code}
            {job.isError && <ErrorState error={job.error} />}
          </div>
        )}
      {suggestions.isError && (
        <ErrorState
          error={suggestions.error}
          retry={() => void suggestions.refetch()}
        />
      )}
      {(suggestion || suggestionOffset > 0) && (
        <section className="answer-suggestion" aria-label="个人答案整理建议">
          <h4>整理建议</h4>
          {suggestion && (
            <>
              <p role="status">
                任务 #{suggestion.id} · {dateLabel(suggestion.created_at, true)}{" "}
                ·{" "}
                {suggestion.status === "completed"
                  ? "待确认"
                  : statusText[suggestion.status]}
              </p>
              {suggestion.status === "completed" && (
                <>
                  <p>
                    {suggestion.entry_id
                      ? `采纳后将更新个人答案 #${suggestion.entry_id}${suggestion.expected_revision ? "（基于 v" + suggestion.expected_revision + "）" : ""}`
                      : "采纳后将新建个人答案"}
                  </p>
                  <Markdown content={suggestion.body_md ?? ""} />
                  <div className="answer-actions">
                    <Button
                      size="sm"
                      disabled={busy || !!edit}
                      onClick={() => decideSuggestion(suggestion.id, "accept")}
                    >
                      采纳为新版本
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => decideSuggestion(suggestion.id, "reject")}
                    >
                      拒绝建议
                    </Button>
                  </div>
                  {edit && <p>请先保存或取消正在编辑的答案。</p>}
                </>
              )}
            </>
          )}
          {(suggestionOffset > 0 || suggestions.data?.has_more) && (
            <div className="answer-actions">
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || !suggestionOffset}
                onClick={() => setSuggestionOffset(suggestionOffset - 1)}
              >
                较新建议
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || !suggestions.data?.has_more}
                onClick={() => setSuggestionOffset(suggestionOffset + 1)}
              >
                较早建议
              </Button>
            </div>
          )}
        </section>
      )}
      <details>
        <summary>导出答案</summary>
        {["json", "markdown"].map((f) => (
          <Button
            key={f}
            variant="ghost"
            size="sm"
            onClick={() =>
              download(
                base + "/export?format=" + f,
                "answers-" + questionId + "." + (f === "json" ? "json" : "md"),
              ).catch(errorToast)
            }
          >
            全部 · {f.toUpperCase()}
          </Button>
        ))}
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            download(
              base +
                "/export?format=json&answer_type=" +
                (activeType === "source" ? "reference" : activeType),
              "answers-" + activeType + ".json",
            ).catch(errorToast)
          }
        >
          仅{labels[activeType]}
        </Button>
      </details>
    </section>
  );
}
