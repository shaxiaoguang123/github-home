import { resumeModel } from "../lib/modelDispatch";
import "./AIStudio.css";
import { reasoningErrors } from "../lib/modelErrors";

import { useRef, useState } from "react";
import { ArrowLeft, FileInput, Plus } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { ModelSetup, protocols, type Registry } from "./ModelSetup";
import { ProviderModels } from "./ProviderModels";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put, download } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import {
  Button,
  Empty,
  ErrorState,
  Field,
  Loading,
  Modal,
  Tabs,
  tabPanel,
} from "./ui";
import { PromptPanel, promptName } from "./PromptStudio";
import { OwnershipSummary, type Ownership } from "./PromptSamples";

interface Preview {
  preview_hash: string;
  config: Registry;
  configured: Record<string, boolean>;
  changes: Record<string, { id: string; action: string }[]>;
  ignored_fields: string[];
}
interface Job {
  attempt: number;
  id: number;
  kind: string;
  status: string;
  model_id: string;
  prompt_group: string;
  prompt_version: number;
  progress_done: number;
  progress_total: number;
  error_code: string;
  calls: number;
  max_calls: number;
  model: string;
  tokens: number | null;
  latency_ms: number;
}
const roles: Record<string, string> = {
  text: "文本提取",
  vision: "视觉识别",
  review: "质量复核",
  answer: "参考答案",
  project: "项目答案",
};
const probes: Record<string, string> = {
  list: "模型列表",
  text: "文本",
  json: "JSON",
  json_schema: "JSON Schema",
  vision: "图片",
  stream_close: "Responses 流式首段与关流",
};
const statuses: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  paused: "已暂停",
  completed: "已完成",
  failed: "失败",
  interrupted: "已中断",
  cancelled: "已取消",
  budget_exceeded: "已达预算",
};
const pretty = (v: unknown) => JSON.stringify(v, null, 2);

function useAction() {
  const [busy, setBusy] = useState(false);
  const client = useQueryClient();
  async function act(fn: () => Promise<void>) {
    setBusy(true);
    try {
      await fn();
      await client.invalidateQueries({ queryKey: ["ai"] });
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return { act, busy };
}
function Checklist({
  label,
  choices,
  value,
  onChange,
}: {
  label: string;
  choices: Record<string, string>;
  value: string[];
  onChange: (v: string[]) => void;
}) {
  return (
    <fieldset className="ai-checks">
      <legend>{label}</legend>
      {Object.entries(choices).map(([k, l]) => (
        <label key={k}>
          <input
            type="checkbox"
            checked={value.includes(k)}
            onChange={(e) =>
              onChange(
                e.target.checked ? [...value, k] : value.filter((x) => x !== k),
              )
            }
          />
          {l}
        </label>
      ))}
    </fieldset>
  );
}
function ImportConfig({
  onClose,
  onSaved,
}: {
  onClose: () => void;
  onSaved: () => void;
}) {
  const { act, busy } = useAction();
  const [source, setSource] = useState("local"),
    [body, setBody] = useState(""),
    [conflict, setConflict] = useState("skip"),
    [preview, setPreview] = useState<Preview | null>(null);
  const req = () => ({
    source,
    text: source === "local" ? "" : body,
    conflict,
  });
  const reset = () => setPreview(null);
  return (
    <div className="model-import">
      <Button
        autoFocus
        className="model-back"
        variant="ghost"
        onClick={onClose}
      >
        <ArrowLeft size={16} /> 模型列表
      </Button>
      <h3>导入配置</h3>
      <div className="model-section">
        <Field label="配置来源">
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              reset();
            }}
          >
            <option value="local">服务端 .api</option>
            <option value="json">应用 JSON</option>
            <option value="yaml">LiteLLM YAML</option>
          </select>
        </Field>
        {source !== "local" ? (
          <>
            <Field label="选择配置文件">
              <input
                type="file"
                accept=".yaml,.yml,.json"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file)
                    void act(async () => {
                      if (file.size > 256000)
                        throw new Error("文件超过 256 KB");
                      setBody(await file.text());
                      reset();
                    });
                }}
              />
            </Field>
            <Field label="配置内容" hint="只填写服务端凭据引用。">
              <textarea
                rows={6}
                value={body}
                onChange={(e) => {
                  setBody(e.target.value);
                  reset();
                }}
              />
            </Field>
          </>
        ) : (
          <p className="muted">
            从项目根目录读取已配置的模型及服务地址。密钥保留在服务端。
          </p>
        )}
        <Field label="相同 ID">
          <select
            value={conflict}
            onChange={(e) => {
              setConflict(e.target.value);
              reset();
            }}
          >
            <option value="skip">保留原配置</option>
            <option value="update">更新已有配置</option>
          </select>
        </Field>
        <div>
          <Button
            busy={busy}
            onClick={() =>
              void act(async () =>
                setPreview(await post("/ai/config/preview", req())),
              )
            }
          >
            预览配置
          </Button>
        </div>
        {preview && (
          <div className="panel ai-stack">
            <h4>确认导入</h4>
            {preview.config.providers.map((p) => (
              <p key={p.id}>
                {p.name} · {protocols[p.protocol]} · {p.base_url} ·{" "}
                {preview.configured[p.id] ? "已配置凭据" : "凭据未配置"}
              </p>
            ))}
            <p>
              {preview.config.providers.length} 个服务 ·{" "}
              {preview.config.models.length} 个模型
            </p>
            {Object.entries(preview.changes).map(([k, rows]) => (
              <div key={k}>
                {rows.map((x) => (
                  <p key={x.id}>
                    {x.id} ·{" "}
                    {
                      (
                        {
                          add: "新增",
                          skip: "跳过",
                          unchanged: "相同",
                          update: "更新",
                        } as Record<string, string>
                      )[x.action]
                    }
                  </p>
                ))}
              </div>
            ))}
            {preview.ignored_fields.length > 0 && (
              <p>未支持的字段：{preview.ignored_fields.join("、")}</p>
            )}
            <div>
              <Button
                busy={busy}
                onClick={() =>
                  void act(async () => {
                    await post("/ai/config/confirm", {
                      ...req(),
                      preview_hash: preview.preview_hash,
                    });
                    setPreview(null);
                    onSaved();
                    toast("模型配置已保存");
                  })
                }
              >
                确认保存
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function ConfigPanel({ data, onJobs }: { data: Registry; onJobs: () => void }) {
  const { act, busy } = useAction();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const providerId = params.get("service") || "";
  function chooseProvider(id: string) {
    setParams({ service: id }, { replace: true });
  }
  const activeProvider =
    data.providers.find((p) => p.id === providerId) || data.providers[0];
  const view = params.get("view") ?? (data.providers.length ? "list" : "add");
  function setView(next: string) {
    setParams(next === "list" ? {} : { view: next }, { replace: true });
  }
  const listRef = useRef<HTMLDivElement>(null);
  function back() {
    setView("list");
    requestAnimationFrame(() =>
      listRef.current
        ?.querySelector<HTMLButtonElement>(
          view === "import" ? ".model-import-button" : ".model-add-button",
        )
        ?.focus(),
    );
  }
  const [binding, setBinding] = useState<Record<string, string>>({}),
    [selected, setSelected] = useState<string[]>([]),
    [tests, setTests] = useState(["text"]);
  const options = Object.fromEntries(
    data.models.map((m) => [
      m.id,
      `${m.model_id} · ${data.providers.find((p) => p.id === m.provider_id)?.name ?? m.provider_id}`,
    ]),
  );
  const streamChoices = tests.includes("stream_close")
    ? Object.fromEntries(
        data.models.map((m) => {
          const responses =
            data.providers.find((p) => p.id === m.provider_id)?.protocol ===
            "openai_responses";
          return [m.id, options[m.id] + (responses ? "" : " · 首段探针不适用")];
        }),
      )
    : options;
  if (view === "add")
    return (
      <ModelSetup
        data={data}
        onClose={data.providers.length ? back : undefined}
        onImport={() => setView("import")}
        initialProvider={params.get("provider")}
        onSaved={(config, message) => {
          client.setQueryData(["ai", "config"], config);
          toast(message || "模型已添加");
          const added = config.models.find(
            (m) => !data.models.some((old) => old.id === m.id),
          );
          back();
          chooseProvider(
            added?.provider_id || params.get("provider") || providerId,
          );
        }}
      />
    );
  if (view === "import")
    return (
      <ImportConfig
        onClose={back}
        onSaved={() => {
          setBinding({});
          back();
        }}
      />
    );
  return (
    <div className="model-library" ref={listRef}>
      <div className="model-toolbar">
        <div>
          <h3>模型库</h3>
          <p className="model-hint">
            {data.providers.length} 个服务 · {data.models.length} 个模型
          </p>
        </div>
        <div className="ai-actions">
          <Button className="model-add-button" onClick={() => setView("add")}>
            <Plus size={16} />
            添加模型
          </Button>
          <Button
            className="model-import-button"
            variant="secondary"
            onClick={() => setView("import")}
          >
            <FileInput size={16} />
            导入配置
          </Button>
        </div>
      </div>
      <div className="v3-providers">
        <nav aria-label="模型供应商">
          {data.providers.map((p) => (
            <button
              type="button"
              key={p.id}
              aria-pressed={p === activeProvider}
              onClick={() => chooseProvider(p.id)}
            >
              <strong>{p.name}</strong>
              <small>
                {data.models.filter((m) => m.provider_id === p.id).length}{" "}
                个模型 ·{" "}
                {!p.enabled
                  ? "已停用"
                  : data.configured[p.id]
                    ? "已配置"
                    : "待配置"}
              </small>
            </button>
          ))}
        </nav>
        <select
          aria-label="当前供应商"
          value={activeProvider?.id || ""}
          onChange={(e) => chooseProvider(e.target.value)}
        >
          {data.providers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        {data.providers
          .filter((p) => p === activeProvider)
          .map((p) => (
            <ProviderModels
              key={p.id}
              provider={p}
              roles={roles}
              data={data}
              onManage={() =>
                setParams({ view: "add", provider: p.id }, { replace: true })
              }
            />
          ))}
      </div>
      {!!data.models.length && (
        <>
          <details className="model-disclosure">
            <summary>
              任务默认模型{" "}
              <span>
                {Object.keys(data.roles).length} / {Object.keys(roles).length}{" "}
                已分配
              </span>
            </summary>
            <div className="model-section">
              <div className="ai-grid">
                {Object.entries(roles).map(([role, label]) => (
                  <Field key={role} label={label}>
                    <select
                      value={binding[role] ?? data.roles[role] ?? ""}
                      onChange={(e) =>
                        setBinding({ ...binding, [role]: e.target.value })
                      }
                    >
                      <option value="">未绑定</option>
                      {Object.entries(options).map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </select>
                  </Field>
                ))}
              </div>
              <div className="ai-actions">
                <Button
                  busy={busy}
                  onClick={() =>
                    void act(async () => {
                      await put("/ai/config/roles", {
                        roles: Object.fromEntries(
                          Object.entries({ ...data.roles, ...binding }).filter(
                            ([, v]) => v,
                          ),
                        ),
                      });
                      toast("角色绑定已保存");
                    })
                  }
                >
                  保存角色
                </Button>
                <Button
                  variant="secondary"
                  onClick={() =>
                    void act(() =>
                      download("/ai/config/export", "ai-config.json"),
                    )
                  }
                >
                  导出配置
                </Button>
              </div>
            </div>
          </details>
          <details className="model-disclosure">
            <summary>高级能力检测</summary>
            <div className="model-section">
              <Checklist
                label="选择模型"
                choices={streamChoices}
                value={selected}
                onChange={setSelected}
              />
              <Checklist
                label="测试项"
                choices={probes}
                value={tests}
                onChange={setTests}
              />
              {tests.includes("stream_close") && (
                <p className="muted">
                  仅向 Responses
                  模型发送固定计数提示，收到首段文本后立即关闭客户端连接。服务端最终用量以供应商记录为准。
                </p>
              )}
              <div>
                <Button
                  disabled={!selected.length || !tests.length}
                  busy={busy}
                  onClick={() =>
                    void act(async () => {
                      const result = await post<{
                        job_ids: number[];
                        skipped: { model_id: string }[];
                      }>("/ai/probe", { models: selected, tests });
                      if (result.skipped?.length)
                        toast(
                          `${result.skipped.length} 个检测不适用于所选协议，已跳过`,
                        );
                      if (result.job_ids.length) onJobs();
                    })
                  }
                >
                  运行所选检测
                </Button>
              </div>
              {Object.entries(data.observations).map(([key, v]) => (
                <p key={key}>
                  {v.id} ·{" "}
                  {data.active_profiles?.[v.id] !== key && "历史配置 · "}
                  {Object.entries(v)
                    .filter(([k]) => k !== "id")
                    .map(([k, r]) => {
                      const label = (
                        {
                          supported: "支持",
                          unsupported: "未通过",
                          unknown: "未确认",
                          not_applicable: "该协议不适用",
                        } as Record<string, string>
                      )[r.status];
                      const observation = `${probes[k] || k} ${label}`;
                      if (
                        k === "stream_close" &&
                        r.client_stream_closed === true
                      ) {
                        return `${observation}，首段 ${r.first_delta_ms} ms，客户端已关闭`;
                      }
                      return observation;
                    })
                    .join(" / ")}
                </p>
              ))}
            </div>
          </details>
        </>
      )}
    </div>
  );
}

interface JobDetail extends Job {
  runs: { index: number; passed?: boolean; ownership_metrics?: Ownership }[];
  results: unknown[];
  evaluation_samples?: { inputs: unknown; expected: unknown }[];
  model_snapshot: { provider: { name: string } };
}
function jobQuery(id: number | null) {
  return {
    queryKey: ["ai", "job", id],
    queryFn: () => api<JobDetail>("/ai/jobs/" + id),
    enabled: id !== null,
    refetchInterval: (q: { state: { data?: JobDetail } }) =>
      ["queued", "running"].includes(q.state.data?.status || "")
        ? 2000
        : (false as const),
  };
}

function EvaluationResult({ job }: { job: JobDetail }) {
  const samples = job.evaluation_samples ?? [];
  const scored = new Map(
    job.runs
      .filter((r) => typeof r.passed === "boolean")
      .map((r) => [r.index, r]),
  );
  const count = [...scored.values()].filter((r) => r.passed).length;
  return (
    <article className="evaluation-result">
      <h4>
        {job.model_snapshot.provider.name} · {job.model} · v{job.prompt_version}
      </h4>
      <p>
        {statuses[job.status]} · {count}/{samples.length} 匹配 ·{" "}
        {job.tokens ?? "未知"} tokens · {(job.latency_ms / 1000).toFixed(1)} 秒
      </p>
      {samples.map((sample, i) => {
        const run = scored.get(i);
        return (
          <details key={i}>
            <summary>
              样本 {i + 1} · {!run ? "未评分" : run.passed ? "匹配" : "有差异"}
            </summary>
            {run?.ownership_metrics && (
              <OwnershipSummary
                metrics={run.ownership_metrics}
                sample={sample}
                result={job.results[i]}
              />
            )}
            <div className="prompt-pair">
              <div>
                <strong>预期字段</strong>
                <pre tabIndex={0}>{pretty(sample.expected)}</pre>
              </div>
              <div>
                <strong>实际输出</strong>
                <pre tabIndex={0}>{pretty(job.results[i]) ?? "暂无输出"}</pre>
              </div>
            </div>
            <details>
              <summary>查看输入</summary>
              <pre tabIndex={0}>{pretty(sample.inputs)}</pre>
            </details>
          </details>
        );
      })}
    </article>
  );
}

function ComparisonRow({ id }: { id: number }) {
  const q = useQuery(jobQuery(id));
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  return q.data.kind === "evaluation" ? (
    <EvaluationResult job={q.data} />
  ) : null;
}

function repeatable(j: Job) {
  return (
    j.kind === "probe" &&
    ["failed", "budget_exceeded", "interrupted", "paused"].includes(j.status) &&
    (j.calls >= j.max_calls || j.status === "budget_exceeded")
  );
}

function JobsPanel() {
  const [params, setParams] = useSearchParams();
  const comparison = [
    ...new Set(
      (params.get("compare") || "")
        .split(",")
        .map(Number)
        .filter((n) => Number.isSafeInteger(n) && n > 0),
    ),
  ].slice(0, 16);
  const { act, busy } = useAction(),
    [selected, setSelected] = useState<number | null>(null),
    [offset, setOffset] = useState(0);
  const q = useQuery({
    queryKey: ["ai", "jobs", offset],
    queryFn: () => api<{ items: Job[] }>(`/ai/jobs?limit=20&offset=${offset}`),
    refetchInterval: (query) =>
      query.state.data?.items.some((j) =>
        ["queued", "running"].includes(j.status),
      )
        ? 2000
        : false,
  });
  const detail = useQuery(jobQuery(selected));
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  return (
    <div className="ai-stack">
      {comparison.length > 0 && (
        <section className="evaluation-comparison">
          <header>
            <h3>评估对比</h3>
            <Button
              variant="ghost"
              onClick={() => setParams({ studio: "jobs" }, { replace: true })}
            >
              收起对比
            </Button>
          </header>
          {comparison.map((id) => (
            <ComparisonRow key={id} id={id} />
          ))}
        </section>
      )}
      {q.data.items.length ? (
        q.data.items.map((j) => (
          <div className="ai-row" key={j.id}>
            <div>
              <strong>
                #{j.id}{" "}
                {j.kind === "probe" ? "能力检测" : promptName(j.prompt_group)}
              </strong>
              <p>
                {j.kind} · {j.model_id} · v{j.prompt_version} ·{" "}
                {statuses[j.status]} · {j.progress_done}/{j.progress_total}
              </p>
              {j.error_code && (
                <small>{reasoningErrors[j.error_code] ?? j.error_code}</small>
              )}
            </div>
            <div className="ai-actions">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setSelected(j.id)}
              >
                查看结果
              </Button>
              {repeatable(j) && (
                <Button
                  size="sm"
                  busy={busy}
                  onClick={() =>
                    void act(async () => {
                      const next = await post<Job>(
                        `/ai/jobs/${j.id}/repeat-probe`,
                      );
                      setSelected(next.id);
                      setOffset(0);
                    })
                  }
                >
                  重新检测
                </Button>
              )}
              {(["queued", "running"].includes(j.status)
                ? ["pause", "cancel"]
                : ["paused", "failed", "interrupted"].includes(j.status)
                  ? repeatable(j)
                    ? ["cancel"]
                    : ["resume", "cancel"]
                  : []
              ).map((action) => (
                <Button
                  variant="ghost"
                  size="sm"
                  key={action}
                  busy={busy}
                  onClick={() =>
                    void act(async () => {
                      if (action === "resume")
                        await resumeModel(j.id, j.attempt, j.error_code);
                      else await post(`/ai/jobs/${j.id}/${action}`);
                    })
                  }
                >
                  {action === "pause"
                    ? "暂停"
                    : action === "resume"
                      ? j.error_code === "result_unknown"
                        ? "确认重发"
                        : "继续"
                      : "取消"}
                </Button>
              ))}
            </div>
          </div>
        ))
      ) : (
        <Empty title="暂无模型任务" />
      )}
      {(offset > 0 || q.data.items.length === 20) && (
        <div className="ai-actions">
          <Button
            disabled={offset === 0}
            onClick={() => setOffset(offset - 20)}
          >
            上一页
          </Button>
          <Button
            disabled={q.data.items.length < 20}
            onClick={() => setOffset(offset + 20)}
          >
            下一页
          </Button>
        </div>
      )}
      <Modal
        open={selected !== null}
        onOpenChange={(o) => {
          if (!o) setSelected(null);
        }}
        title={`任务 #${selected} · 执行记录`}
      >
        {detail.isError ? (
          <ErrorState error={detail.error} />
        ) : detail.data ? (
          <div className="ai-stack">
            <p>
              {statuses[detail.data.status]} · {detail.data.calls} 次调用 ·{" "}
              {detail.data.tokens ?? "未知"} tokens ·{" "}
              {(detail.data.latency_ms / 1000).toFixed(1)} 秒
            </p>
            {detail.data.kind === "evaluation" && (
              <EvaluationResult job={detail.data} />
            )}
            <h4>验证记录</h4>
            <pre>{pretty(detail.data.runs)}</pre>
            {detail.data.kind !== "evaluation" && (
              <>
                <h4>结果</h4>
                <pre>{pretty(detail.data.results)}</pre>
              </>
            )}
          </div>
        ) : (
          <Loading />
        )}
      </Modal>
    </div>
  );
}

export function AIStudio() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("studio") || "config";
  function setTab(next: string) {
    if (next === tab) return;
    setParams(next === "config" ? {} : { studio: next });
  }
  const q = useQuery({
    queryKey: ["ai", "config"],
    queryFn: () => api<Registry>("/ai/config"),
  });
  return (
    <section className="ai-stack model-studio">
      <header className="studio-head">
        <h1>模型服务</h1>
        <Tabs
          group="ai-studio"
          value={tab}
          onChange={(next) => {
            setTab(next);
            if (next === "config") void q.refetch();
          }}
          items={[
            { value: "config", label: "AI 模型" },
            { value: "prompts", label: "Prompt Studio" },
            { value: "jobs", label: "AI 任务" },
          ]}
        />
      </header>
      <div {...tabPanel("ai-studio", tab)}>
        {tab === "jobs" ? (
          <JobsPanel />
        ) : q.isError ? (
          <ErrorState error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : tab === "config" ? (
          <ConfigPanel data={q.data} onJobs={() => setTab("jobs")} />
        ) : (
          <PromptPanel
            registry={q.data}
            onJobs={(ids) =>
              setParams({ studio: "jobs", compare: ids.join(",") })
            }
          />
        )}
      </div>
    </section>
  );
}
