import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { FlaskConical, Save } from "lucide-react";
import { api, post } from "../lib/api";
import { clearDraft, readDraft, writeDraft } from "../lib/privateDrafts";
import { toast } from "../lib/store";
import { useRecoverableChanges } from "./DraftNavigation";
import { MarkdownEditor } from "./markdown/Editor";
import { changedLines } from "./RevisionChanges";
import { Button, ErrorState, Field, Loading, Modal } from "./ui";
import type { Registry } from "./ModelSetup";
import { SourceSampler } from "./PromptSamples";
import "./PromptStudio.css";

const descriptions: Record<string, [string, string]> = {
  markdown_repair: [
    "Markdown 整理与复查",
    "检查题干与答案的排版，保护代码、公式和原意，无法确定时留待核对。",
  ],
  category_repair: ["分类复查", "复查归类不明的候选题。"],
  import_layout: ["版面与原文", "识别章节、正文、页边文字和表格。"],
  import_boundaries: ["拆题与跨页", "核对题首、题干、选项和答案的来源范围。"],
  single_taxonomy: ["单题重新分类", "仅建议分类和知识点，手动采用后保存。"],
  import_granularity: ["分类粒度", "结合已有层级，区分独立技术与具体考点。"],
  faq_taxonomy: ["文档问答分类", "按题目与原答判断插件、宿主工具和语言各自的作用。"],
  import_taxonomy: ["主分类", "先复用已有分类，再决定是否新增。"],
  import_tags: ["知识标签", "优先匹配已有标签和别名。"],
  import_duplicates: ["重复题判断", "保留可能重复或存在冲突的原文。"],
  import_quality: ["独立复核", "逐题核对原文和分类，存疑项交给你处理。"],
  import_repair: ["局部修复", "模型返回无效分配后，只修复当前片段。"],
  answer_writing: ["参考答案写作", "控制回答深度、口述表达与不确定性说明。"],
  qa_extraction: [
    "题目提取",
    "从资料中划分题干、答案和原文块，处理跨页与缺失答案。",
  ],
  review_and_reflection: [
    "复核与感悟",
    "页图识别、题目复核、个人答案整理和模拟面试追问共用此模板。",
  ],
  knowledge_enrichment: ["知识与作答", "为题目生成参考答案、口述要点与追问。"],
  project_grounding: [
    "项目证据",
    "依据项目档案和已选证据生成项目回答、关联建议。",
  ],
  content_normalization: [
    "Markdown 整理",
    "整理导入的文字，在笔记中改写选区或提取知识。",
  ],
  evidence_research: [
    "证据研究",
    "研究工作台用它提取来源中的发现，再将核验后的发现写入报告。",
  ],
  document_analysis: [
    "文档结构",
    "保留给文档结构样本评估。正式拆题使用「题目提取」，能力检测有独立的固定指令。",
  ],
};
export function promptName(group: string) {
  return descriptions[group]?.[0] ?? group;
}

interface Version {
  id: number;
  version: number;
  system_prompt: string;
  examples: unknown[];
}
interface Versions {
  active_id: number;
  versions: Version[];
}
interface Draft {
  id: number;
  body: string;
  examples: string;
}
const pretty = (value: unknown) => JSON.stringify(value, null, 2);
const asDraft = (v: Version): Draft => ({
  id: v.id,
  body: v.system_prompt,
  examples: pretty(v.examples),
});

function parseArray(text: string, label: string) {
  let result: unknown;
  try {
    result = JSON.parse(text);
  } catch {
    throw new Error(`请检查${label}中的 JSON 格式。`);
  }
  if (!Array.isArray(result)) throw new Error(`${label}需要使用 JSON 数组。`);
  return result;
}

export function PromptPanel({
  registry,
  onJobs,
}: {
  registry: Registry;
  onJobs: (ids: number[]) => void;
}) {
  const [params, setParams] = useSearchParams();
  const catalog = useQuery({
    queryKey: ["ai", "prompts"],
    queryFn: () => api<{ groups: string[] }>("/ai/prompts"),
  });
  const groups = catalog.data?.groups ?? [];
  const requested = params.get("template") ?? "";
  const group = groups.includes(requested) ? requested : "qa_extraction";
  const versions = useQuery({
    queryKey: ["ai", "prompt", group],
    queryFn: () => api<Versions>("/ai/prompts/" + group),
    enabled: !!catalog.data,
  });
  if (catalog.isError)
    return (
      <ErrorState error={catalog.error} retry={() => void catalog.refetch()} />
    );
  if (!catalog.data) return <Loading />;
  const select = (template: string) =>
    setParams({ studio: "prompts", template });
  const ordered = [...groups].sort(
    (a, b) =>
      Object.keys(descriptions).indexOf(a) -
      Object.keys(descriptions).indexOf(b),
  );
  return (
    <div className="prompt-workspace">
      <aside className="prompt-templates">
        <nav aria-label="提示词模板">
          <h2>任务模板</h2>
          {ordered.map((id) => (
            <button
              key={id}
              type="button"
              aria-current={id === group || undefined}
              onClick={() => select(id)}
            >
              {promptName(id)}
            </button>
          ))}
        </nav>
        <Field label="模板">
          <select value={group} onChange={(e) => select(e.target.value)}>
            {ordered.map((id) => (
              <option key={id} value={id}>
                {promptName(id)}
              </option>
            ))}
          </select>
        </Field>
      </aside>
      {versions.isError ? (
        <ErrorState
          error={versions.error}
          retry={() => void versions.refetch()}
        />
      ) : versions.data ? (
        <VersionEditor
          key={group}
          group={group}
          data={versions.data}
          registry={registry}
          onJobs={onJobs}
        />
      ) : (
        <Loading />
      )}
    </div>
  );
}

function VersionEditor({
  group,
  data,
  registry,
  onJobs,
}: {
  group: string;
  data: Versions;
  registry: Registry;
  onJobs: (ids: number[]) => void;
}) {
  const client = useQueryClient();
  const active = data.versions.find((v) => v.id === data.active_id)!;
  const storage = "prompt:" + group;
  const [draft, setDraft] = useState<Draft>(() => {
    const saved = readDraft<Draft>(storage);
    return saved && data.versions.some((v) => v.id === saved.id)
      ? saved
      : asDraft(active);
  });
  const [editorKey, resetEditor] = useState(0);
  const [switchTo, setSwitchTo] = useState<Version | null>(null);
  const [busy, setBusy] = useState<"save" | "publish" | null>(null);
  const [error, setError] = useState("");
  const saving = useRef(false);
  const chosen = data.versions.find((v) => v.id === draft.id) ?? active;
  let normalizedExamples = draft.examples;
  try {
    normalizedExamples = pretty(JSON.parse(draft.examples));
  } catch {
    /* Preserve unfinished input until validation. */
  }
  const dirty =
    draft.body !== chosen.system_prompt ||
    normalizedExamples !== pretty(chosen.examples);
  const cacheKey = ["ai", "prompt", group];
  const keepDraft = dirty || busy === "save";
  useRecoverableChanges(storage, keepDraft ? draft : null, !!busy);
  useEffect(() => {
    if (!keepDraft) clearDraft(storage);
  }, [keepDraft, storage]);

  function choose(v: Version) {
    clearDraft(storage);
    setDraft(asDraft(v));
    resetEditor((n) => n + 1);
    setSwitchTo(null);
    setError("");
  }
  async function save() {
    if (saving.current || busy || !dirty) return;
    saving.current = true;
    setBusy("save");
    setError("");
    try {
      const v = await post<Version>("/ai/prompts/" + group, {
        system_prompt: draft.body,
        examples: parseArray(draft.examples, "示例"),
      });
      client.setQueryData<Versions>(
        cacheKey,
        (old) =>
          old && {
            ...old,
            versions: [v, ...old.versions.filter((item) => item.id !== v.id)],
          },
      );
      // Only move the comparison base. Text typed while the request was in flight stays editable.
      setDraft((current) => ({ ...current, id: v.id }));
      toast(`已保存版本 v${v.version}`);
      void client.invalidateQueries({
        queryKey: ["generation-prompts", group],
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试。");
    } finally {
      saving.current = false;
      setBusy(null);
    }
  }
  async function publish() {
    setBusy("publish");
    setError("");
    try {
      await post(`/ai/prompts/${group}/publish/${chosen.id}`);
      client.setQueryData<Versions>(
        cacheKey,
        (old) => old && { ...old, active_id: chosen.id },
      );
      toast(`已发布 v${chosen.version}`);
      void client.invalidateQueries({
        queryKey: ["generation-prompts", group],
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "发布失败，请重试。");
    } finally {
      setBusy(null);
    }
  }
  const changes = [
    ["系统提示词", active.system_prompt, draft.body],
    ["示例", pretty(active.examples), normalizedExamples],
  ].filter(([, before, after]) => before !== after);
  return (
    <section className="prompt-editor">
      <header>
        <div>
          <h2>{promptName(group)}</h2>
          <p>{descriptions[group]?.[1]}</p>
        </div>
        <Field label="已保存版本">
          <select
            disabled={!!busy}
            value={chosen.id}
            onChange={(e) => {
              const v = data.versions.find(
                (item) => item.id === Number(e.target.value),
              )!;
              if (dirty) setSwitchTo(v);
              else choose(v);
            }}
          >
            {data.versions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version}
                {v.id === active.id ? " · 当前发布" : ""}
              </option>
            ))}
          </select>
        </Field>
      </header>
      <div className="prompt-state">
        <h3>系统提示词</h3>
        <span role="status">
          {dirty
            ? "有未保存的修改"
            : chosen.id === active.id
              ? "当前发布"
              : `已发布 v${active.version}`}
        </span>
      </div>
      <MarkdownEditor
        key={editorKey}
        label="系统提示词"
        value={draft.body}
        onChange={(body) => setDraft((current) => ({ ...current, body }))}
        onSave={() => void save()}
        compact
        minHeight="160px"
      />
      {error && (
        <p role="alert" className="model-error">
          {error}
        </p>
      )}
      <div className="ai-actions">
        <Button
          busy={busy === "save"}
          disabled={!!busy || !dirty}
          onClick={() => void save()}
        >
          <Save size={16} />
          保存新版本
        </Button>
        <Button
          variant="secondary"
          busy={busy === "publish"}
          disabled={!!busy || dirty || chosen.id === active.id}
          onClick={() => void publish()}
        >
          发布所选版本
        </Button>
        {dirty && (
          <Button
            variant="ghost"
            disabled={!!busy}
            onClick={() => setSwitchTo(chosen)}
          >
            放弃修改
          </Button>
        )}
      </div>
      <details className="prompt-examples">
        <summary>示例 · {chosen.examples.length} 条已保存</summary>
        <Field
          label="Few-shot 示例（JSON 数组）"
          hint="示例随提示词发送。业务任务会附加自己的输入资料和输出格式。"
        >
          <textarea
            rows={7}
            spellCheck={false}
            value={draft.examples}
            onChange={(e) => {
              const examples = e.target.value;
              setDraft((current) => ({ ...current, examples }));
            }}
          />
        </Field>
      </details>
      <details>
        <summary>与当前发布版本比较</summary>
        {changes.length ? (
          changes.map(([label, before, after]) => {
            const diff = changedLines(before, after);
            return (
              <section key={label}>
                <h4>
                  {label} · 从第 {diff.line} 行开始
                </h4>
                <div className="prompt-pair">
                  <div>
                    <strong>已发布 v{active.version}</strong>
                    <pre tabIndex={0}>{diff.previous || "空"}</pre>
                  </div>
                  <div>
                    <strong>当前编辑</strong>
                    <pre tabIndex={0}>{diff.current || "空"}</pre>
                  </div>
                </div>
              </section>
            );
          })
        ) : (
          <p>内容与已发布版本相同。</p>
        )}
      </details>
      <Modal
        open={!!switchTo}
        onOpenChange={(open) => {
          if (!open) setSwitchTo(null);
        }}
        title="放弃未保存的修改？"
        description={
          switchTo ? `将载入 v${switchTo.version} 的提示词和示例。` : undefined
        }
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setSwitchTo(null)}>
            继续编辑
          </Button>
          <Button variant="danger" onClick={() => switchTo && choose(switchTo)}>
            放弃并载入
          </Button>
        </div>
      </Modal>
      <Evaluation
        group={group}
        versions={data.versions}
        chosen={chosen}
        registry={registry}
        onJobs={onJobs}
      />
    </section>
  );
}

const extractionExample = [
  {
    inputs: {
      blocks: [
        ["p1-b1", "1. 什么是缓存穿透？"],
        ["p1-b2", "请求的数据在缓存和数据库中都不存在，"],
        ["p2-b1", "因此请求会反复访问数据库。"],
        ["p2-b2", "2. 如何缓解缓存雪崩？"],
      ],
      output_contract:
        "返回 questions 数组。每个元素只含 question（题首块 ID）和 answers（按原文顺序排列的答案块 ID 数组）。",
    },
    expected: {
      questions: [
        { question: "p1-b1", answers: ["p1-b2", "p2-b1"] },
        { question: "p2-b2", answers: [] },
      ],
    },
  },
];

function OutgoingInputs({ text }: { text: string }) {
  try {
    const rows = parseArray(text, "样本");
    return (
      <>
        {rows.map((row, i) => (
          <div key={i}>
            <strong>样本 {i + 1}</strong>
            <pre tabIndex={0}>{pretty(row?.inputs) ?? "缺少 inputs"}</pre>
          </div>
        ))}
      </>
    );
  } catch (err) {
    return (
      <p role="alert">{err instanceof Error ? err.message : "样本格式无效"}</p>
    );
  }
}

function Evaluation({
  group,
  versions,
  chosen,
  registry,
  onJobs,
}: {
  group: string;
  versions: Version[];
  chosen: Version;
  registry: Registry;
  onJobs: (ids: number[]) => void;
}) {
  const storage = "prompt-samples:" + group;
  const initial = group === "qa_extraction" ? pretty(extractionExample) : "[]";
  const [samples, setSamples] = useState(
    () => readDraft<string>(storage) ?? initial,
  );
  const [sampling, setSampling] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const editor = useRef<HTMLTextAreaElement>(null);
  function editSamples(value: string) {
    setSamples(value);
    setError("");
    if (value === initial) clearDraft(storage);
    else writeDraft(storage, value);
  }
  const [selected, setSelected] = useState<number[] | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ids = selected ?? [chosen.id];
  async function evaluate() {
    setBusy(true);
    setError("");
    try {
      const rows = parseArray(samples, "样本");
      if (!rows.length || rows.length > 20)
        throw new Error("每次评估需要 1 到 20 条样本。");
      if (
        rows.some(
          (row) =>
            !row ||
            typeof row !== "object" ||
            !row.inputs ||
            !row.expected ||
            !Object.keys(row.expected).length,
        )
      )
        throw new Error("每条样本都需要 inputs 和至少一个 expected 字段。");
      const result = await post<{ job_ids: number[] }>("/ai/evaluation", {
        versions: ids,
        models,
        samples: rows,
      });
      onJobs(result.job_ids);
    } catch (err) {
      setError(err instanceof Error ? err.message : "评估失败，请重试。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="prompt-eval">
      <h3>
        <FlaskConical size={18} />
        样本评估
      </h3>
      <p>
        选择已保存的版本和模型。每条样本会发送 inputs，预期字段 expected
        留在本地逐项核对。
      </p>
      <div className="prompt-pair">
        <fieldset className="ai-checks">
          <legend>测试版本</legend>
          {[chosen, ...versions.filter((v) => v.id !== chosen.id)].map((v) => (
            <label key={v.id}>
              <input
                type="checkbox"
                checked={ids.includes(v.id)}
                disabled={ids.length >= 4 && !ids.includes(v.id)}
                onChange={(e) =>
                  setSelected(
                    e.target.checked
                      ? [...ids, v.id]
                      : ids.filter((id) => id !== v.id),
                  )
                }
              />
              v{v.version}
            </label>
          ))}
        </fieldset>
        <fieldset className="ai-checks">
          <legend>比较模型</legend>
          {registry.models.length ? (
            registry.models.map((m) => {
              const p = registry.providers.find(
                (row) => row.id === m.provider_id,
              );
              const enabled =
                !!p?.enabled && registry.configured[m.provider_id];
              return (
                <label key={m.id}>
                  <input
                    type="checkbox"
                    checked={models.includes(m.id)}
                    disabled={
                      !enabled || (models.length >= 4 && !models.includes(m.id))
                    }
                    onChange={(e) =>
                      setModels(
                        e.target.checked
                          ? [...models, m.id]
                          : models.filter((id) => id !== m.id),
                      )
                    }
                  />
                  {p?.name} · {m.model_id}
                  {!enabled && " · 连接待配置"}
                </label>
              );
            })
          ) : (
            <p>先在「AI 模型」添加模型。</p>
          )}
        </fieldset>
      </div>
      {group === "qa_extraction" && (
        <details
          className="sample-picker"
          open={sampling}
          onToggle={(e) => setSampling(e.currentTarget.open)}
        >
          <summary>从已确认资料取样</summary>
          {sampling && (
            <SourceSampler
              current={samples}
              edited={
                samples !== initial &&
                !!samples.trim() &&
                samples.trim() !== "[]"
              }
              onUse={(value) => {
                editSamples(value);
                setSampling(false);
                requestAnimationFrame(() => editor.current?.focus());
                toast("原文块和预期归属已载入样本。");
              }}
            />
          )}
        </details>
      )}
      <Field
        label="测试样本（JSON 数组）"
        hint={
          group === "qa_extraction"
            ? "点击「开始评估」会把样本中的原文文本发送到所选模型。请先核对内容和模型。"
            : "每条样本包含 inputs 和 expected 两个对象。"
        }
      >
        <textarea
          ref={editor}
          rows={8}
          spellCheck={false}
          value={samples}
          onChange={(e) => editSamples(e.target.value)}
        />
      </Field>
      <details onToggle={(e) => setPreviewOpen(e.currentTarget.open)}>
        <summary>查看将发送的样本内容</summary>
        <p>每个模型将收到所选版本的提示词、示例和以下输入。</p>
        {previewOpen && <OutgoingInputs text={samples} />}
      </details>
      {models.length > 0 && (
        <p className="send-destinations">
          发送至{" "}
          {registry.models
            .filter((m) => models.includes(m.id))
            .map((m) => {
              const provider = registry.providers.find(
                (p) => p.id === m.provider_id,
              );
              return (
                provider?.name +
                " · " +
                m.model_id +
                "（" +
                provider?.base_url +
                "）"
              );
            })
            .join("、")}
        </p>
      )}
      {error && (
        <p role="alert" className="model-error">
          {error}
        </p>
      )}
      <div>
        <Button
          disabled={!ids.length || !models.length}
          busy={busy}
          onClick={() => void evaluate()}
        >
          开始评估
        </Button>
      </div>
    </section>
  );
}
