import { Link } from "react-router-dom";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { IRBlock } from "./DocumentPage";
import { api, post } from "../lib/api";
import { errorToast, toast } from "../lib/store";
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
  results: {
    page: number;
    body_md: string;
    transcription_md?: string;
    parts?: { block_id: string | null; body_md: string }[];
  }[];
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
  blocks,
  activeBlock,
  draft,
}: {
  jid: number;
  version: string;
  page: number;
  blocks: IRBlock[];
  activeBlock?: string;
  draft?: {
    key: string;
    label: string;
    permits: (id: string) => boolean;
    append: (md: string) => void;
  };
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [chosenModel, setModel] = useState("");
  const [focus, setFocus] = useState("general");
  const [block, setBlock] = useState("");
  const [appended, setAppended] = useState("");
  const scope = new URLSearchParams({
    document_version: version,
    page: String(page),
    focus,
    ...(block && { block_id: block }),
  }).toString();
  const historyKey = ["page-inspection-history", jid, scope];
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const registry = useQuery({
    queryKey: ["ai-config-import"],
    queryFn: () => api<Registry>("/ai/config"),
    enabled: open,
  });
  const history = useQuery({
    queryKey: historyKey,
    queryFn: () =>
      api<{ job_id: number | null }>(`/v2/import/${jid}/inspect-page?${scope}`),
    enabled: open,
  });
  const jobId = history.data?.job_id;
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
              <Field label="复核重点">
                <select
                  value={focus}
                  onChange={(e) => setFocus(e.target.value)}
                >
                  <option value="general">通用复核</option>
                  <option value="formula">公式转写 · LaTeX</option>
                  <option value="table">二维表转写 · Markdown</option>
                </select>
              </Field>
              <Field label="原文范围">
                <select
                  value={block}
                  onChange={(e) => setBlock(e.target.value)}
                >
                  <option value="">当前整页</option>
                  {blocks
                    .filter((b) => b.page === page)
                    .map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.id} · {b.raw_text.slice(0, 60)}
                      </option>
                    ))}
                </select>
              </Field>
              {activeBlock &&
                activeBlock !== block &&
                blocks.some((b) => b.page === page && b.id === activeBlock) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setBlock(activeBlock)}
                  >
                    使用原文已定位块 {activeBlock}
                  </Button>
                )}
              <Button
                variant="secondary"
                disabled={
                  !selected ||
                  active ||
                  busy ||
                  history.isLoading ||
                  history.isError
                }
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
                        focus,
                        block_id: block || null,
                      },
                    );
                    qc.setQueryData(historyKey, { job_id: result.job_id });
                    setAppended("");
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
          {history.isError && (
            <ErrorState
              error={history.error}
              retry={() => void history.refetch()}
            />
          )}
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
                      {r.parts?.length ? (
                        r.parts.map((part, index) => (
                          <div className="page-transcription" key={index}>
                            <Markdown content={part.body_md} />
                            {part.block_id && (
                              <Link
                                to={`/workspace/import/${jid}?version=${encodeURIComponent(version)}&block=${encodeURIComponent(part.block_id)}`}
                              >
                                定位原文 · {part.block_id}
                              </Link>
                            )}
                          </div>
                        ))
                      ) : (
                        <Markdown content={r.body_md} />
                      )}
                      {r.transcription_md && (
                        <div className="sr-controls">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() =>
                              void act(async () => {
                                await navigator.clipboard.writeText(
                                  r.transcription_md!,
                                );
                                toast("转写已复制");
                              })
                            }
                          >
                            复制转写
                          </Button>
                          {draft && draft.permits(block) && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={appended === jobId + ":" + draft.key}
                              onClick={() => {
                                draft.append(r.transcription_md!);
                                setAppended(jobId + ":" + draft.key);
                                toast("已附到草稿，待校对后保存");
                              }}
                            >
                              {draft.label}
                            </Button>
                          )}
                        </div>
                      )}
                    </section>
                  ))}
              </div>
            ))}
        </div>
      )}
    </details>
  );
}
