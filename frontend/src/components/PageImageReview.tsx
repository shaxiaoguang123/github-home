import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../lib/api";
import { errorToast } from "../lib/store";
import { Button, ErrorState, Field, Loading } from "./ui";
import { Markdown } from "./markdown/Deferred";

interface Registry {
  models: {
    id: string;
    provider_id: string;
    model_id: string;
    capabilities: string[];
  }[];
  providers: { id: string; enabled: boolean }[];
  roles: Record<string, string>;
  configured: Record<string, boolean>;
}
interface Inspection {
  status: string;
  model: string;
  calls: number;
  max_calls: number;
  error_code?: string;
  results: { page: number; body_md: string }[];
}
const statuses: Record<string, string> = {
  queued: "等待模型",
  running: "复核中",
  completed: "复核完成",
  failed: "复核失败",
  cancelled: "已取消",
  paused: "已暂停",
  interrupted: "已中断",
  budget_exceeded: "已达预算",
};

export function PageImageReview({
  jid,
  version,
  page,
}: {
  jid: number;
  version: string;
  page: number;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [chosenModel, setModel] = useState("");
  const [submitted, setSubmitted] = useState(0);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const registry = useQuery({
    queryKey: ["ai-config-import"],
    queryFn: () => api<Registry>("/ai/config"),
    enabled: open,
  });
  const history = useQuery({
    queryKey: ["import-review", jid],
    queryFn: () =>
      api<{
        jobs_document_version?: string;
        latest_page_inspection_ids?: Record<string, number>;
      }>(`/v2/import/${jid}/review`),
    enabled: open,
  });
  const jobId = Math.max(
    submitted,
    (history.data?.jobs_document_version === version
      ? history.data?.latest_page_inspection_ids?.[page]
      : 0) || 0,
  );
  const job = useQuery({
    queryKey: ["page-inspection-job", jobId],
    queryFn: () => api<Inspection>(`/ai/jobs/${jobId}`),
    enabled: open && !!jobId,
    refetchInterval: (q) =>
      ["queued", "running"].includes(q.state.data?.status || "") ? 1500 : false,
  });
  const models =
    registry.data?.models.filter(
      (m) =>
        (m.capabilities.includes("vision") ||
          m.id === registry.data.roles.vision) &&
        registry.data.configured[m.provider_id] &&
        registry.data.providers.some(
          (p) => p.id === m.provider_id && p.enabled,
        ),
    ) || [];
  const selected = models.find(
    (m) => m.id === (chosenModel || registry.data?.roles.vision),
  );
  const active =
    !!jobId && (!job.data || ["queued", "running"].includes(job.data.status));
  async function act(request: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    try {
      await request();
    } catch (e) {
      errorToast(e);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return (
    <details
      className="page-image-review"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>用视觉模型核对此页</summary>
      {open && (
        <div>
          {registry.isError ? (
            <ErrorState
              error={registry.error}
              retry={() => void registry.refetch()}
            />
          ) : registry.isLoading ? (
            <Loading />
          ) : (
            <>
              <Field label="接收完整页图的模型">
                <select
                  value={selected?.id || ""}
                  onChange={(e) => setModel(e.target.value)}
                >
                  <option value="">
                    {models.length ? "选择视觉模型" : "尚未配置支持图片的模型"}
                  </option>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.provider_id} / {m.model_id}
                    </option>
                  ))}
                </select>
              </Field>
              <Button
                variant="secondary"
                disabled={!selected || active || busy}
                onClick={() =>
                  void act(async () => {
                    if (!selected) return;
                    const result = await post<{ job_id: number }>(
                      `/v2/import/${jid}/inspect-page`,
                      {
                        document_version: version,
                        page,
                        model_id: selected.id,
                        allow_page_image: true,
                      },
                    );
                    setSubmitted(result.job_id);
                    await qc.invalidateQueries({
                      queryKey: ["import-review", jid],
                    });
                  })
                }
              >
                发送第 {page} 页完整图像并复核
              </Button>
            </>
          )}
          {history.isError && <ErrorState error={history.error} />}
          {!!jobId &&
            (job.isError ? (
              <ErrorState error={job.error} retry={() => void job.refetch()} />
            ) : (
              <div role="status">
                <strong>
                  任务 #{jobId} ·{" "}
                  {statuses[job.data?.status || "queued"] || job.data?.status}
                </strong>
                {job.data && (
                  <p>
                    {job.data.model} · {job.data.calls}/{job.data.max_calls}{" "}
                    次调用 {job.data.error_code}
                  </p>
                )}
                {job.data &&
                  [
                    "queued",
                    "running",
                    "paused",
                    "failed",
                    "interrupted",
                  ].includes(job.data.status) && (
                    <div className="sr-controls">
                      {(
                        (active
                          ? ["pause", "cancel"]
                          : ["resume", "cancel"]) as (
                          | "pause"
                          | "resume"
                          | "cancel"
                        )[]
                      ).map((action) => (
                        <Button
                          key={action}
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={() =>
                            void act(async () => {
                              await post(`/ai/jobs/${jobId}/${action}`);
                              await job.refetch();
                            })
                          }
                        >
                          {
                            {
                              pause: "暂停复核",
                              resume: "继续复核",
                              cancel: "取消复核",
                            }[action]
                          }
                        </Button>
                      ))}
                    </div>
                  )}
                {job.data?.results
                  .filter((r) => r.page === page)
                  .map((r, i) => (
                    <section key={i} aria-label="页图复核建议">
                      <h3>复核建议</h3>
                      <Markdown content={r.body_md} />
                    </section>
                  ))}
              </div>
            ))}
        </div>
      )}
    </details>
  );
}
