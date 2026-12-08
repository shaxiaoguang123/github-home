import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, params, refresh, upload } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import { errorToast, toast } from "../lib/store";
import type { PageResult } from "../lib/types";
import { Button, ErrorState, Loading, Modal } from "./ui";

type ImageFile = {
  id: number;
  name: string;
  mime_type: string;
  url: string;
  is_public: boolean;
};
const localImage = (url: string) => /^\/api\/files\/\d+\/download$/.test(url);

/** Image selection changes content references only. Publication is a separate,
 * explicit dependency review; uploads remain private. */
export function ProjectMediaPicker({
  cover,
  images,
  onChangeCover,
  onChangeImages,
  disabled = false,
}: {
  cover: string;
  images: string[];
  onChangeCover: (url: string) => void;
  onChangeImages: (urls: string[]) => void;
  disabled?: boolean;
}) {
  const [selecting, select] = useState<"cover" | "images" | null>(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [progress, setProgress] = useState<number | null>(null);
  const [uploading, setUploading] = useState<"cover" | "images" | null>(null);
  const currentImages = useRef(images);
  currentImages.current = images;
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const term = useDebounce(search);
  const query = useQuery({
    queryKey: ["files", "image-picker", term, page],
    queryFn: ({ signal }) =>
      api<PageResult<ImageFile>>(
        "/files?" + params({ kind: "image", q: term, page, page_size: 24 }),
        { signal },
      ),
    enabled: !!selecting,
  });
  function choose(file: ImageFile, target = selecting) {
    if (
      !target ||
      !file.mime_type.startsWith("image/") ||
      !localImage(file.url)
    )
      return;
    if (target === "cover") {
      onChangeCover(file.url);
      select(null);
    } else if (!currentImages.current.includes(file.url)) {
      const next = [...currentImages.current, file.url];
      currentImages.current = next;
      onChangeImages(next);
    }
  }
  async function add(files: FileList | null, target: "cover" | "images") {
    if (!files?.length || uploading || disabled) return;
    if (files.length > 20) {
      errorToast(new Error("一次最多上传 20 张图片，请分批添加。"));
      return;
    }
    setUploading(target);
    setProgress(0);
    let added = 0;
    try {
      for (const file of Array.from(files)) {
        if (!/\.(?:png|jpe?g|webp)$/i.test(file.name))
          throw new Error("请选择 PNG、JPEG 或 WebP 图片。");
        const result = (await upload(file, "/files", (value) => {
          if (mounted.current) setProgress(value);
        })) as ImageFile;
        if (!mounted.current) return;
        if (!result.mime_type.startsWith("image/") || !localImage(result.url))
          throw new Error("服务器未返回可使用的图片。");
        choose(result, target);
        added++;
      }
      await refresh("files");
      if (mounted.current)
        toast(`已添加 ${added} 张图片，保存内容后关联生效。`);
    } catch (error) {
      if (mounted.current) errorToast(error);
    } finally {
      if (mounted.current) {
        setUploading(null);
        setProgress(null);
      }
    }
  }
  function browse(target: "cover" | "images") {
    setSearch("");
    setPage(1);
    select(target);
  }
  function reorder(index: number, offset: number) {
    const next = [...images],
      destination = index + offset;
    if (destination < 0 || destination >= next.length) return;
    [next[index], next[destination]] = [next[destination], next[index]];
    onChangeImages(next);
  }
  const busy = disabled || !!uploading;
  return (
    <section className="project-media" aria-label="项目图片">
      <header>
        <h3>封面与项目图片</h3>
        <p className="muted">
          上传或选择已有图片。公开发布时会单独检查附件授权。
        </p>
      </header>
      <div className="project-cover-picker">
        <div>
          <strong>项目封面</strong>
          {cover &&
            (localImage(cover) ? (
              <img
                src={cover}
                alt="当前项目封面"
                className="project-cover-preview"
              />
            ) : (
              <p className="muted">
                保留现有外部封面地址；为保护隐私，此处不自动加载。
              </p>
            ))}
          {!cover && <p className="muted">尚未选择封面。</p>}
        </div>
        <div className="project-media-actions">
          <label className="button button-secondary project-upload">
            上传封面
            <input
              aria-label="上传项目封面"
              type="file"
              accept=".png,.jpg,.jpeg,.webp"
              disabled={busy}
              onChange={(event) => {
                void add(event.target.files, "cover");
                event.target.value = "";
              }}
            />
          </label>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => browse("cover")}
          >
            从附件选择封面
          </Button>
          {cover && (
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => onChangeCover("")}
            >
              移除封面
            </Button>
          )}
        </div>
      </div>
      <div className="project-media-actions">
        <label className="button button-secondary project-upload">
          上传项目图片
          <input
            aria-label="上传项目图片"
            type="file"
            accept=".png,.jpg,.jpeg,.webp"
            multiple
            disabled={busy}
            onChange={(event) => {
              void add(event.target.files, "images");
              event.target.value = "";
            }}
          />
        </label>
        <Button
          variant="secondary"
          disabled={busy}
          onClick={() => browse("images")}
        >
          从附件选择图片
        </Button>
        <span className="muted">{images.length} 张图片</span>
      </div>
      {progress !== null && (
        <div role="status" className="upload-status">
          正在上传图片 {progress}%<progress value={progress} max={100} />
        </div>
      )}
      <ol className="project-media-grid">
        {images.map((url, index) => (
          <li key={url + ":" + index}>
            {localImage(url) ? (
              <img src={url} alt={`项目图片 ${index + 1}`} loading="lazy" />
            ) : (
              <p>现有外部图片 {index + 1}（未自动加载）</p>
            )}
            <div className="project-media-actions">
              <Button
                size="sm"
                variant="ghost"
                disabled={busy || index === 0}
                aria-label={`上移图片 ${index + 1}`}
                onClick={() => reorder(index, -1)}
              >
                上移
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy || index === images.length - 1}
                aria-label={`下移图片 ${index + 1}`}
                onClick={() => reorder(index, 1)}
              >
                下移
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                aria-label={`移除图片 ${index + 1}`}
                onClick={() =>
                  onChangeImages(images.filter((_, i) => i !== index))
                }
              >
                移除
              </Button>
            </div>
          </li>
        ))}
      </ol>
      <Modal
        title={selecting === "cover" ? "选择项目封面" : "选择项目图片"}
        open={!!selecting}
        onOpenChange={(open) => {
          if (!open) select(null);
        }}
        wide
      >
        <label>
          搜索已有图片
          <input
            value={search}
            maxLength={200}
            placeholder="输入文件名"
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(1);
            }}
          />
        </label>
        {query.isLoading || term !== search ? (
          <Loading />
        ) : query.isError ? (
          <ErrorState error={query.error} retry={() => void query.refetch()} />
        ) : (
          <>
            <div className="media-library-grid">
              {query.data?.items
                .filter((file) => file.mime_type.startsWith("image/"))
                .map((file) => (
                  <button
                    key={file.id}
                    type="button"
                    disabled={
                      selecting === "images" && images.includes(file.url)
                    }
                    aria-pressed={
                      selecting === "images" && images.includes(file.url)
                    }
                    onClick={() => choose(file)}
                    aria-label={`选择图片 ${file.name}`}
                  >
                    {localImage(file.url) && (
                      <img src={file.url} alt="" loading="lazy" />
                    )}
                    <span>{file.name}</span>
                    <small>
                      {selecting === "images" &&
                        images.includes(file.url) &&
                        "已加入图库 · "}
                      {file.is_public ? "已有公开授权" : "私有附件"}
                    </small>
                  </button>
                ))}
            </div>
            {!query.data?.items.length && (
              <p className="muted">没有匹配的图片，可以上传一张。</p>
            )}
            <div className="pagination">
              <Button
                variant="ghost"
                disabled={page === 1}
                onClick={() => setPage(page - 1)}
              >
                上一页
              </Button>
              <span>第 {page} 页</span>
              <Button
                variant="ghost"
                disabled={page * 24 >= (query.data?.total || 0)}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </Button>
            </div>
          </>
        )}
        <Button onClick={() => select(null)}>完成选择</Button>
      </Modal>
    </section>
  );
}
