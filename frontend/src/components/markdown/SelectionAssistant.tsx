import { Link } from "react-router-dom";
import { useState, type RefObject } from "react";
import { editorText, suggestedEdit } from "./sourceText";
import type { EditorView } from "@codemirror/view";
import { useQuery } from "@tanstack/react-query";
import { api, post } from "../../lib/api";
import { errorToast, toast } from "../../lib/store";
import { Button, Field, ErrorState, Loading } from "../ui";

export interface NoteScope {
  id: number;
  version: number;
  saved: boolean;
}
interface Job {
  id: number;
  version: number;
  start: number;
  quote: string;
  action: "rewrite" | "extract";
  status: string;
  model_id: string;
  provider_id: string;
  prompt_version: number;
  error_code: string;
  body_md: string;
}
interface Registry {
  models: { id: string; provider_id: string; model_id: string }[];
  providers: { id: string; enabled: boolean; name: string }[];
  roles: { text?: string };
  active_profiles: Record<string, string>;
  configured: Record<string, boolean>;
}
const labels: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  completed: "已完成",
  failed: "失败",
  paused: "已暂停",
  interrupted: "已中断",
  cancelled: "已取消",
  budget_exceeded: "已达预算",
};

export function SelectionAssistant({
  scope,
  source,
  view,
  quote,
  start,
  close,
}: {
  scope: NoteScope;
  source: string;
  view: RefObject<EditorView | null>;
  quote: string;
  start: number;
  close: () => void;
}) {
  const [action, setAction] = useState<"rewrite" | "extract">("rewrite");
  const [chosen, setChosen] = useState("");
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<number>();
  const path = `/v2/notes/${scope.id}/selection-suggestions`;
  const config = useQuery({
    queryKey: ["ai", "config"],
    queryFn: () => api<Registry>("/ai/config"),
  });
  const jobs = useQuery({
    queryKey: ["selection-suggestions", scope.id],
    queryFn: () => api<{ items: Job[] }>(path),
    refetchInterval: (q) =>
      q.state.data?.items.some((j) => ["queued", "running"].includes(j.status))
        ? 1800
        : false,
  });
  const job =
    jobs.data?.items.find((j) => j.id === picked) || jobs.data?.items[0];
  const models =
    config.data?.models.filter(
      (m) =>
        config.data?.configured[m.provider_id] &&
        config.data.providers.some((p) => p.id === m.provider_id && p.enabled),
    ) || [];
  const model =
    models.find((m) => m.id === chosen) ||
    models.find((m) => m.id === config.data?.roles.text) ||
    models[0];
  const sendable =
    scope.saved && !!quote.trim() && Array.from(quote).length <= 6000;
  async function act(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
      await jobs.refetch();
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  function apply(j: Job) {
    const editor = view.current;
    if (!editor || !scope.saved || scope.version !== j.version) return;
    const rawStart = Array.from(source).slice(0, j.start).join("").length;
    if (
      source.slice(rawStart, rawStart + j.quote.length) !== j.quote ||
      editor.state.doc.toString() !== editorText(source)
    ) {
      toast("选区已变化，请重新选取");
      return;
    }
    const from = editorText(source.slice(0, rawStart)).length;
    const to = from + editorText(j.quote).length;
    editor.dispatch({
      changes: suggestedEdit(
        editor.state.doc.toString(),
        from,
        to,
        j.body_md,
        j.action,
      ),
    });
    close();
    editor.focus();
    toast("建议已应用到编辑器，可撤销");
  }
  return (
    <section className="note-assistant" aria-label="AI 选区助手">
      <header>
        <strong>AI 选区助手</strong>
        <Button variant="ghost" size="sm" onClick={close}>
          收起
        </Button>
      </header>
      {!scope.saved && <p>保存当前笔记后即可处理选区。</p>}
      {quote ? (
        <pre aria-label="将发送的选区">{quote}</pre>
      ) : (
        <p>在正文中选中文字，重新打开助手即可发送。</p>
      )}
      {Array.from(quote).length > 6000 && <p>每次最多选择 6,000 字。</p>}
      {config.isError ? (
        <ErrorState error={config.error} retry={() => void config.refetch()} />
      ) : config.isLoading ? (
        <Loading />
      ) : !model ? (
        <Link className="text-link" to="/workspace/models">配置文本模型</Link>
      ) : (
        <div className="selection-controls">
          <Field label="发送至模型">
            <select
              value={model.id}
              onChange={(e) => setChosen(e.target.value)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {
                    config.data?.providers.find((p) => p.id === m.provider_id)
                      ?.name
                  }{" "}
                  · {m.model_id} ({m.id})
                </option>
              ))}
            </select>
          </Field>
          <Field label="处理方式">
            <select
              value={action}
              onChange={(e) => setAction(e.target.value as typeof action)}
            >
              <option value="rewrite">改写选区</option>
              <option value="extract">提取知识要点</option>
            </select>
          </Field>
          <Button
            size="sm"
            busy={busy}
            disabled={!sendable}
            onClick={() =>
              void act(async () => {
                const submitted = await post<Job>(path, {
                  version: scope.version,
                  start,
                  quote,
                  action,
                  model_id: model.id,
                  profile_hash: config.data!.active_profiles[model.id],
                });
                setPicked(submitted.id);
              })
            }
          >
            发送所选文字
          </Button>
          <small>至多 2 次调用，预算 32,768 tokens。</small>
        </div>
      )}
      {jobs.isError && (
        <ErrorState error={jobs.error} retry={() => void jobs.refetch()} />
      )}
      {job && (
        <section className="note-job">
          <Field label="最近任务">
            <select
              value={job.id}
              onChange={(e) => setPicked(Number(e.target.value))}
            >
              {jobs.data?.items.map((j) => (
                <option value={j.id} key={j.id}>
                  #{j.id} · {j.action === "rewrite" ? "选区改写" : "知识要点"} ·{" "}
                  {labels[j.status] || j.status}
                </option>
              ))}
            </select>
          </Field>
          <p>
            笔记 v{job.version} · {job.provider_id} / {job.model_id} · Prompt v
            {job.prompt_version}
            {job.error_code && " · " + job.error_code}
          </p>
          {["queued", "running", "paused", "interrupted"].includes(
            job.status,
          ) && (
            <Button
              variant="ghost"
              size="sm"
              busy={busy}
              onClick={() =>
                void act(async () => {
                  await post(`/ai/jobs/${job.id}/cancel`);
                })
              }
            >
              取消任务
            </Button>
          )}
          {["paused", "interrupted"].includes(job.status) && (
            <Button
              variant="secondary"
              size="sm"
              busy={busy}
              onClick={() =>
                void act(async () => {
                  await post(`/ai/jobs/${job.id}/resume`);
                })
              }
            >
              恢复任务
            </Button>
          )}
          {job.body_md && (
            <>
              <div className="revision-columns">
                <div>
                  <strong>原选区</strong>
                  <pre>{job.quote}</pre>
                </div>
                <div>
                  <strong>
                    {job.action === "rewrite" ? "改写建议" : "知识要点"}
                  </strong>
                  <pre>{job.body_md}</pre>
                </div>
              </div>
              {scope.version === job.version && scope.saved ? (
                <Button size="sm" onClick={() => apply(job)}>
                  {job.action === "rewrite"
                    ? "接受并替换选区"
                    : "将要点插入选区后"}
                </Button>
              ) : (
                <p>当前正文已变化，建议保留供对照。</p>
              )}
            </>
          )}
        </section>
      )}
    </section>
  );
}
