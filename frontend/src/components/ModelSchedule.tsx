import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, put } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, Modal, Field } from "./ui";

type Settings = {
  limit: number;
  automatic: boolean;
  paused: boolean;
  rpm: number;
  timeout: number;
  retries: number;
  group: string;
  group_limit: number;
  extract_limit: number;
  review_limit: number;
  format_limit: number;
  answer_limit: number;
};
type Runtime = {
  id: string;
  revision: number;
  settings: Settings;
  defaults: Settings;
  hard_limit: number;
  effective: number;
  inflight: number;
  queued: number;
  uncertain: number;
  reason: string;
  blocked: string;
  cooldown_seconds: number;
  enabled: boolean;
};
const advanced = [
  ["timeout", "单次超时（秒）", 5, 900],
  ["retries", "网络自动重试次数", 0, 5],
  ["rpm", "每分钟请求上限", 0, 100000],
  ["group_limit", "共享组并发上限", 1, 64],
  ["extract_limit", "拆题并发上限", 0, 64],
  ["format_limit", "Markdown 审查并发上限", 0, 64],
  ["review_limit", "复核并发上限", 0, 64],
  ["answer_limit", "答案并发上限", 0, 64],
] as const;

export function ModelSchedule({ provider }: { provider?: string }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["model-runtime"],
    queryFn: () => api<{ providers: Runtime[] }>("/v3/ai/runtime"),
    refetchInterval: (q) =>
      q.state.data?.providers.some(
        (p) => p.inflight || p.queued || p.cooldown_seconds,
      )
        ? 1500
        : 12000,
  });
  const [editing, set] = useState<Runtime | null>(null),
    [busy, wait] = useState(false);
  const rows =
    q.data?.providers?.filter((p) =>
      provider ? p.id === provider : p.enabled,
    ) ?? [];
  async function save(p: Runtime, clear = false) {
    wait(true);
    try {
      await put(
        "/v3/ai/providers/" + encodeURIComponent(p.id) + "/scheduling",
        { ...p.settings, expected_revision: p.revision, clear_error: clear },
      );
      set(null);
      toast("设置已保存，新请求按当前上限派发");
    } catch (e) {
      errorToast(e);
    } finally {
      wait(false);
      void qc.invalidateQueries({ queryKey: ["model-runtime"] });
    }
  }
  if (q.isError)
    return (
      <p role="alert">
        无法读取模型调度。
        <Button variant="ghost" onClick={() => void q.refetch()}>
          重试
        </Button>
      </p>
    );
  if (!rows.length && !editing) return null;
  const s = editing?.settings;
  function patch(values: Partial<Settings>) {
    set((old) => old && { ...old, settings: { ...old.settings, ...values } });
  }
  return (
    <section aria-label="模型并发" className="dispatch-settings">
      {rows.map((p) => (
        <div className="dispatch-row" key={p.id}>
          <div>
            <strong>{provider ? "模型并发" : p.id}</strong> ·{" "}
            {p.settings.automatic ? "自动" : "手动"}
            <p>
              在途 {p.inflight} · 有效上限 {p.effective} · 设置{" "}
              {p.settings.limit} · 排队 {p.queued}
            </p>
            {p.uncertain > 0 && (
              <small>含 {p.uncertain} 个结果未知的请求，暂时保留额度。</small>
            )}
            {p.reason && (
              <small>
                {p.reason}
                {p.cooldown_seconds > 0
                  ? " · " + p.cooldown_seconds + " 秒"
                  : ""}
              </small>
            )}
            {p.inflight > p.effective && <small> 正等待已发请求结束。</small>}
          </div>
          <div className="v3-controls">
            <Button variant="secondary" size="sm" onClick={() => set(p)}>
              调整并发
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              onClick={() =>
                void save({
                  ...p,
                  settings: { ...p.settings, paused: !p.settings.paused },
                })
              }
            >
              {p.settings.paused ? "恢复派发" : "暂停派发"}
            </Button>
            {p.blocked && (
              <Button
                size="sm"
                disabled={busy}
                onClick={() => {
                  if (
                    confirm(
                      "请先修复并测试模型连接。恢复后将继续派发排队任务，单独暂停的任务仍需手动继续。",
                    )
                  )
                    void save(p, true);
                }}
              >
                已修复，解除阻塞
              </Button>
            )}
          </div>
        </div>
      ))}
      <Modal
        open={!!editing}
        title="调整模型并发"
        onOpenChange={(v) => {
          if (!v) set(null);
        }}
      >
        {editing && s && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void save(editing);
            }}
          >
            <p>
              {editing.id}{" "}
              的所有任务共享此设置。降低上限会等待在途请求完成。并发越高，费用可能产生得越快。
            </p>
            <Field label="最大并发数">
              <input
                type="number"
                required
                min={1}
                max={editing.hard_limit}
                value={s.limit || ""}
                onChange={(e) => patch({ limit: Number(e.target.value) })}
              />
            </Field>
            <div className="v3-controls">
              {[1, 2, 4, 8, 16]
                .filter((n) => n <= editing.hard_limit)
                .map((n) => (
                  <button
                    type="button"
                    key={n}
                    onClick={() => patch({ limit: n })}
                  >
                    {n}
                  </button>
                ))}
              <small>上限 {editing.hard_limit}</small>
            </div>
            <Field label="并发模式">
              <select
                value={s.automatic ? "auto" : "manual"}
                onChange={(e) =>
                  patch({ automatic: e.target.value === "auto" })
                }
              >
                <option value="manual">手动指定</option>
                <option value="auto">自动调节，不超过设置值</option>
              </select>
            </Field>
            <details>
              <summary>高级设置</summary>
              <p>
                共享同一服务额度的供应商请填写同一组名。组内采用最低组上限。每分钟和各阶段上限填
                0 表示不单独限制。
              </p>
              <Field label="共享额度组">
                <input
                  value={s.group}
                  maxLength={80}
                  placeholder="可选，字母、数字、点、横线或下划线"
                  onChange={(e) => patch({ group: e.target.value })}
                />
              </Field>
              {advanced.map(([key, label, min, max]) => (
                <Field key={key} label={label}>
                  <input
                    type="number"
                    min={min}
                    max={max}
                    required
                    value={s[key]}
                    onChange={(e) => patch({ [key]: Number(e.target.value) })}
                  />
                </Field>
              ))}
            </details>
            <div className="modal-actions">
              <Button
                type="button"
                variant="ghost"
                onClick={() => patch({ ...editing.defaults, paused: s.paused })}
              >
                恢复默认
              </Button>
              <Button type="submit" busy={busy}>
                应用设置
              </Button>
            </div>
          </form>
        )}
      </Modal>
    </section>
  );
}
