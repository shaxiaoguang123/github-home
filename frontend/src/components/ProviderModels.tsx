import { ModelSchedule } from "./ModelSchedule";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Radio, Server } from "lucide-react";
import { api, ApiError, post, put } from "../lib/api";
import { effortLabel, ReasoningEffort } from "./ReasoningEffort";
import { toast } from "../lib/store";
import { reasoningErrors } from "../lib/modelErrors";
import { Button } from "./ui";
import {
  protocols,
  type Model,
  type Provider,
  type Registry,
} from "./ModelSetup";

export function ProviderModels({
  data,
  provider,
  roles,
  onManage,
}: {
  data: Registry;
  provider: Provider;
  roles: Record<string, string>;
  onManage: () => void;
}) {
  const { id, enabled } = provider;
  const rows = data.models.filter((m) => m.provider_id === id);
  return (
    <section className="model-provider" aria-label={provider.name}>
      <div className="model-provider-heading">
        <Server size={19} aria-hidden="true" />
        <h4>{provider.name}</h4>
        <span className="model-status">
          {!enabled
            ? "已停用"
            : data.configured[id]
              ? provider.credential_ref === "none"
                ? "本机免密"
                : "凭据就绪"
              : "凭据待配置"}
        </span>
        <Button
          variant="ghost"
          className="manage-connection"
          disabled={!enabled}
          onClick={onManage}
        >
          管理连接
        </Button>
      </div>
      <p className="model-endpoint">
        {protocols[provider.protocol] || provider.protocol} ·{" "}
        <code>{provider.base_url}</code>
      </p>
      <ModelSchedule provider={id} />
      {rows.length ? (
        <ul>
          {rows.map((m) => {
            const profile = data.active_profiles?.[m.id];
            const assigned = Object.entries(data.roles)
              .filter(([, mid]) => mid === m.id)
              .map(([role]) => roles[role]);
            return (
              <ModelRow
                key={profile ?? m.id}
                model={m}
                levels={data.reasoning_options?.[m.id] ?? []}
                profile={profile}
                assigned={assigned}
                enabled={enabled && data.configured[id]}
                observation={
                  profile ? data.observations[profile]?.text?.status : undefined
                }
              />
            );
          })}
        </ul>
      ) : (
        <p className="model-hint">此服务还没有模型。</p>
      )}
    </section>
  );
}

function ModelRow({
  model,
  assigned,
  levels,
  profile,
  enabled,
  observation,
}: {
  model: Model;
  assigned: string[];
  levels: string[];
  profile?: string;
  enabled: boolean;
  observation?: string;
}) {
  const client = useQueryClient();
  const [editingEffort, setEditingEffort] = useState(false);
  const [draftEffort, setDraftEffort] = useState(
    model.reasoning_effort ?? null,
  );
  const [savingEffort, setSavingEffort] = useState(false);
  const [effortError, setEffortError] = useState("");
  const trigger = "reasoning-trigger-" + model.id;
  function closeEffort() {
    setEditingEffort(false);
    requestAnimationFrame(() => document.getElementById(trigger)?.focus());
  }
  async function saveEffort() {
    setSavingEffort(true);
    setEffortError("");
    try {
      const updated = await put<Registry>(
        "/ai/config/models/" + encodeURIComponent(model.id) + "/reasoning",
        {
          reasoning_effort: draftEffort,
          expected_profile: profile,
        },
      );
      client.setQueryData(["ai", "config"], updated);
      toast("推理强度已保存");
      closeEffort();
    } catch (err) {
      const message = err instanceof Error ? err.message : "无法保存推理强度。";
      if (err instanceof ApiError && err.status === 409) {
        toast(message);
        await client.invalidateQueries({ queryKey: ["ai", "config"] });
      }
      setEffortError(message);
    } finally {
      setSavingEffort(false);
    }
  }
  const [job, setJob] = useState<number>();
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const status = useQuery({
    queryKey: ["ai", "quick-text", job],
    queryFn: () =>
      api<{ status: string; error_code: string }>("/ai/jobs/" + job),
    enabled: !!job,
    refetchInterval: (q) =>
      ["queued", "running"].includes(q.state.data?.status ?? "queued")
        ? 1200
        : false,
  });
  const state = status.data?.status;
  const pending =
    !!job &&
    !status.isError &&
    (!state || ["queued", "running"].includes(state));
  useEffect(() => {
    if (job && state && !pending)
      void client.invalidateQueries({ queryKey: ["ai", "config"] });
  }, [client, job, state, pending]);
  async function testText() {
    setSending(true);
    setError("");
    try {
      const batch = await post<{ job_ids: number[] }>("/ai/probe", {
        models: [model.id],
        tests: ["text"],
      });
      setJob(batch.job_ids[0]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "无法开始文本测试。");
    } finally {
      setSending(false);
    }
  }
  const passed = state === "completed" || (!job && observation === "supported");
  let label = "文本未测试";
  if (sending || pending)
    label = state === "running" ? "正在测试文本…" : "测试排队中…";
  else if (error) label = error;
  else if (status.isError && job) label = "读取任务失败，可在 AI 任务中查看";
  else if (passed) label = "文本已通过";
  else if (job || observation)
    label =
      state && ["cancelled", "paused", "interrupted"].includes(state)
        ? "测试已中断"
        : observation === "unknown" && !job
          ? "文本待验证"
          : "文本未通过";
  return (
    <li className="model-row">
      <div>
        <strong className="model-id">{model.model_id}</strong>
        <span className="model-hint">
          {assigned.length ? assigned.join("、") : "尚未分配用途"}
        </span>
      </div>
      <div className="model-row-actions">
        <span
          role="status"
          className={passed && !pending && !error ? "model-pass" : undefined}
        >
          {passed && !pending && !error && <Check size={15} />} {label}
          {state === "failed" &&
            status.data?.error_code &&
            ` · ${reasoningErrors[status.data.error_code] ?? status.data.error_code}`}
        </span>
        <Button
          id={trigger}
          variant="secondary"
          aria-expanded={editingEffort}
          disabled={savingEffort}
          onClick={() => {
            setDraftEffort(model.reasoning_effort ?? null);
            setEffortError("");
            setEditingEffort(!editingEffort);
          }}
        >
          推理强度 · {effortLabel(model.reasoning_effort)}
        </Button>
        <Button
          variant="secondary"
          disabled={!enabled || pending}
          busy={sending}
          onClick={() => void testText()}
        >
          <Radio size={15} />
          测试文本
        </Button>
      </div>
      {editingEffort && (
        <div className="model-effort-editor">
          <ReasoningEffort
            levels={levels}
            value={draftEffort}
            onChange={setDraftEffort}
            disabled={savingEffort}
          />
          {effortError && (
            <p className="model-error" role="alert">
              {effortError}
            </p>
          )}
          <div className="ai-actions">
            <Button
              busy={savingEffort}
              disabled={
                !profile || (model.reasoning_effort ?? null) === draftEffort
              }
              onClick={() => void saveEffort()}
            >
              保存强度
            </Button>
            <Button
              variant="ghost"
              disabled={savingEffort}
              onClick={closeEffort}
            >
              关闭
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}
