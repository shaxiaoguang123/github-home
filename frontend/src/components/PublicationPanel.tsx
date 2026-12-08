import { useCallback, useEffect, useRef, useState } from "react";
import { Eye, Globe, RefreshCw, ShieldCheck } from "lucide-react";
import { api, patch, post, refresh } from "../lib/api";
import { toast } from "../lib/store";
import type { Content } from "../lib/types";
import { AnonymousReadContext } from "./AnonymousReadContext";
import { ContentReading } from "./ContentReading";
import { Badge, Button, ErrorState, Loading, Modal } from "./ui";

type PublicationAttachment = {
  id: number;
  original_name: string;
  mime_type: string;
  is_public: boolean;
  is_import_source: boolean;
  available: boolean;
  can_publish: boolean;
  reason: string;
};
type PublicationCheck = {
  content_id: number;
  version: number;
  published: boolean;
  public_url: string;
  attachments: PublicationAttachment[];
  warnings: string[];
  blockers: { attachment_id: number; reason: string }[];
};

function VisitorPreview({ id }: { id: number }) {
  const [result, setResult] = useState<Content | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError(null);
    void fetch(`/api/public/content/${id}`, {
      credentials: "omit",
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok)
          throw new Error(
            response.status === 404
              ? "访客暂时无法访问。请检查内容发布状态及公开模块开关。"
              : "访客预览读取失败，请重试。",
          );
        const content: Content = await response.json();
        if (!controller.signal.aborted) setResult(content);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted)
          setError(reason instanceof Error ? reason : new Error("预览失败"));
      });
    return () => controller.abort();
  }, [id, attempt]);
  if (error)
    return <ErrorState error={error} retry={() => setAttempt((n) => n + 1)} />;
  if (!result) return <Loading />;
  return (
    <AnonymousReadContext.Provider value>
      <article className="visitor-preview">
        <p className="form-hint">
          <ShieldCheck size={14} /> 正文及图片均通过不带登录凭据的请求读取。
        </p>
        <h1 className="private-reading-title">{result.title}</h1>
        <ContentReading content={result} />
      </article>
    </AnonymousReadContext.Provider>
  );
}

export function PublicationPanel({
  contentId,
  version,
  dirty,
  busy,
  request = 0,
  prepare,
  onChangeContent,
}: {
  contentId: number;
  version: number;
  dirty: boolean;
  busy: boolean;
  request?: number;
  prepare: () => Promise<Content | undefined>;
  onChangeContent: (content: Content) => void;
}) {
  const [open, setOpen] = useState(false);
  const [check, setCheck] = useState<PublicationCheck | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [working, setWorking] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState(false);
  const processing = useRef(false);
  const prepareRef = useRef(prepare);
  prepareRef.current = prepare;
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const inspect = useCallback(async () => {
    if (processing.current) return;
    processing.current = true;
    setOpen(true);
    setCheck(null);
    setWorking(true);
    setError(null);
    setSelected([]);
    setPreview(false);
    try {
      const saved = await prepareRef.current();
      if (!saved) throw new Error("请先处理未保存的内容，再重新检查发布依赖。");
      const result = await api<PublicationCheck>(
        `/content/${contentId}/publication-check`,
      );
      if (result.content_id !== contentId)
        throw new Error("发布检查对应的内容已改变，请重新进入当前内容。");
      if (mounted.current) setCheck(result);
    } catch (reason) {
      if (mounted.current) setError(reason);
    } finally {
      processing.current = false;
      if (mounted.current) setWorking(false);
    }
  }, [contentId]);
  const seenRequest = useRef(0);
  useEffect(() => {
    if (request > seenRequest.current) {
      seenRequest.current = request;
      void inspect();
    }
  }, [request, inspect]);
  const stale = !!check && (dirty || check.version !== version);
  async function authorize() {
    if (!check || processing.current || stale || !selected.length) return;
    processing.current = true;
    setWorking(true);
    setError(null);
    try {
      const result = await post<PublicationCheck>(
        `/content/${contentId}/publication-files`,
        {
          attachment_ids: selected,
          version: check.version,
        },
      );
      if (mounted.current) {
        setCheck(result);
        setSelected([]);
      }
      await refresh("files", "publication-check");
      toast("已授权所选附件用于这篇公开内容");
    } catch (reason) {
      if (mounted.current) setError(reason);
    } finally {
      processing.current = false;
      if (mounted.current) setWorking(false);
    }
  }
  async function publish() {
    if (
      !check ||
      error ||
      check.content_id !== contentId ||
      processing.current ||
      stale ||
      check.blockers.length
    )
      return;
    processing.current = true;
    setWorking(true);
    setError(null);
    try {
      const content = await patch<Content>(`/content/${contentId}`, {
        version: check.version,
        visibility: "public",
        status: "published",
      });
      onChangeContent(content);
      const result = await api<PublicationCheck>(
        `/content/${contentId}/publication-check`,
      );
      if (mounted.current) setCheck(result);
      await refresh();
      toast(
        result.published
          ? "内容已公开，可检查访客预览"
          : "已保存发布状态，请开启对应公开模块",
      );
    } catch (reason) {
      if (mounted.current) setError(reason);
    } finally {
      processing.current = false;
      if (mounted.current) setWorking(false);
    }
  }
  return (
    <section className="publication-check" aria-label="公开发布检查">
      <Button
        variant="secondary"
        disabled={busy}
        onClick={() => void inspect()}
      >
        <Globe size={15} /> 检查并发布
      </Button>
      <p className="form-hint">
        发布前核对图片与附件；私人答案、笔记及原始导入资料保持私有。
      </p>
      <Modal
        open={open}
        onOpenChange={(value) => !working && setOpen(value)}
        title="公开发布检查"
        wide
      >
        <p>
          只检查访客将看到的正文、封面、图库和明确关联的附件。逐项勾选你准备公开的文件。
        </p>
        {working && !check && <Loading />}
        {!!error && <ErrorState error={error} retry={() => void inspect()} />}
        {check && (
          <>
            {check.warnings.map((warning) => (
              <p className="form-hint" key={warning}>
                {warning}
              </p>
            ))}
            {stale && (
              <p className="inline-error" role="status">
                内容已修改，请重新检查后继续发布。
              </p>
            )}
            {!check.attachments.length && (
              <p className="empty-inline">这篇内容没有需要授权的本地附件。</p>
            )}
            <div className="publication-files">
              {check.attachments.map((attachment) => (
                <label className="publication-file" key={attachment.id}>
                  <input
                    type="checkbox"
                    aria-label={`公开附件 ${attachment.original_name}`}
                    checked={selected.includes(attachment.id)}
                    disabled={
                      working ||
                      stale ||
                      attachment.is_public ||
                      !attachment.can_publish
                    }
                    onChange={(event) =>
                      setSelected((current) =>
                        event.target.checked
                          ? [...current, attachment.id]
                          : current.filter((id) => id !== attachment.id),
                      )
                    }
                  />
                  <span>
                    <strong>{attachment.original_name}</strong>
                    <small>
                      {attachment.reason || "已授权在当前公开内容中展示"}
                    </small>
                  </span>
                  <Badge tone={attachment.is_public ? "green" : "neutral"}>
                    {attachment.is_public
                      ? "已授权"
                      : attachment.is_import_source
                        ? "原始资料"
                        : "待确认"}
                  </Badge>
                </label>
              ))}
            </div>
            <div className="modal-actions publication-actions">
              <Button
                variant="ghost"
                disabled={working}
                onClick={() => void inspect()}
              >
                <RefreshCw size={14} />
                重新检查
              </Button>
              {!!selected.length && (
                <Button
                  variant="secondary"
                  busy={working}
                  disabled={stale}
                  onClick={() => void authorize()}
                >
                  公开选中的 {selected.length} 个附件
                </Button>
              )}
              {!check.published && (
                <Button
                  busy={working}
                  disabled={stale || !!error || !!check.blockers.length}
                  onClick={() => void publish()}
                >
                  确认公开发布
                </Button>
              )}
              {check.published && (
                <Button
                  variant="secondary"
                  disabled={working || stale}
                  onClick={() => setPreview((value) => !value)}
                >
                  <Eye size={14} />
                  {preview ? "收起访客预览" : "访客预览"}
                </Button>
              )}
            </div>
            {!!check.blockers.length && (
              <p className="form-hint">
                所有引用文件处理完成后才能发布。原始导入资料请移除引用，或另行上传经过整理的公开文件。
              </p>
            )}
            {preview && <VisitorPreview id={contentId} />}
          </>
        )}
      </Modal>
    </section>
  );
}
