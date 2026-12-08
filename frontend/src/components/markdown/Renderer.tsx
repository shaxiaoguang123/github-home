import { layout, imageStyle } from "./imageLayout";
import {
  useEffect,
  useContext,
  useState,
  memo,
  useId,
  isValidElement,
  type ReactNode,
} from "react";
import ReactMarkdown from "react-markdown";
import { remarkPlugins, rehypePlugins } from "./pipeline.mjs";
import { Copy, Check, ExternalLink } from "lucide-react";
import { Modal, IconButton } from "../ui";
import { safeUrl } from "../../lib/hooks";
import "katex/dist/katex.min.css";
import { withHeadings } from "./headings";
export { headingId } from "./headings";
import { errorToast, useResolvedTheme } from "../../lib/store";
import {
  AnonymousReadContext,
  anonymousApiPath,
  anonymousFilePath,
  useAnonymousImage,
} from "../AnonymousReadContext";
export function plainText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(plainText).join("");
  if (isValidElement(node))
    return plainText((node.props as { children?: ReactNode }).children);
  return "";
}
export function Mermaid({ code }: { code: string }) {
  const id = useId().replace(/:/g, "");
  const theme = useResolvedTheme();
  const [svg, setSvg] = useState(""),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const m = (await import("mermaid")).default;
        m.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: theme === "dark" ? "dark" : "neutral",
          fontFamily: "system-ui",
          suppressErrorRendering: true,
        });
        const result = await m.render("mermaid" + id, code);
        if (alive) {
          setSvg(result.svg);
          setError("");
        }
      } catch {
        if (alive) setError("图表语法有误，请检查 Mermaid 内容。");
      }
    })();
    return () => {
      alive = false;
    };
  }, [code, id, theme]);
  return error ? (
    <div className="inline-error">
      {error}
      <pre>{code}</pre>
    </div>
  ) : (
    <div
      className="mermaid-diagram"
      role="img"
      aria-label="Mermaid 图表"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <IconButton
      label="复制代码"
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1500);
      }}
    >
      {done ? <Check size={15} /> : <Copy size={15} />}
    </IconButton>
  );
}
function LocalImage({
  src,
  alt,
  format,
}: {
  src?: string;
  alt?: string;
  format?: unknown;
}) {
  const [open, setOpen] = useState(false);
  const { anonymous, url, failed } = useAnonymousImage(src);
  if (!src) return null;
  const local = anonymous
    ? !!anonymousApiPath(src)
    : src.startsWith("/api/files/") || src.startsWith("/api/import/");
  if (!local)
    return (
      <span className="external-image-note">
        外部图片未自动加载{" "}
        {safeUrl(src) && (
          <a href={src} target="_blank" rel="noreferrer">
            查看原图 <ExternalLink size={12} />
          </a>
        )}
      </span>
    );
  if (anonymous && !url)
    return (
      <span className="external-image-note" role="status">
        {failed
          ? "访客无法读取此图片，请核对发布权限。"
          : "正在以访客身份读取图片…"}
      </span>
    );
  return (
    <>
      <button
        style={format ? imageStyle(layout(format)) : undefined}
        className="markdown-image"
        onClick={() => setOpen(true)}
        aria-label="放大图片"
      >
        <img src={url} alt={alt || "附件图片"} loading="lazy" />
        {layout(format).caption && <small>{layout(format).caption}</small>}
      </button>
      <Modal open={open} onOpenChange={setOpen} title={alt || "图片"} wide>
        <img className="lightbox-image" src={url} alt={alt || "附件图片"} />
      </Modal>
    </>
  );
}
export const Markdown = memo(function Markdown({
  content = "",
  toc = false,
  documentTitle,
  images,
}: {
  content?: string;
  toc?: boolean;
  documentTitle?: string;
  images?: Record<string, unknown>;
}) {
  const instance = useId();
  const anonymous = useContext(AnonymousReadContext);
  useEffect(() => {
    if (!toc || !location.hash) return;
    try {
      document
        .getElementById(decodeURIComponent(location.hash.slice(1)))
        ?.scrollIntoView();
    } catch {
      /* An invalid URL fragment has no heading target. */
    }
  }, [content, toc]);
  return (
    <div className={toc ? "reading-layout" : ""}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={[
          ...rehypePlugins,
          [
            withHeadings,
            { toc, prefix: toc ? "" : instance + "-", documentTitle },
          ],
        ]}
        components={{
          a: ({ href, children }) =>
            anonymous && anonymousApiPath(href) ? (
              <button
                type="button"
                className="anonymous-download"
                onClick={async () => {
                  const path = anonymousFilePath(href);
                  if (!path) {
                    errorToast(new Error("访客预览不提供私人资料链接。"));
                    return;
                  }
                  try {
                    const response = await fetch(path, {
                      credentials: "omit",
                      cache: "no-store",
                    });
                    if (!response.ok)
                      throw new Error("访客无法下载此附件，请检查公开权限。");
                    const url = URL.createObjectURL(await response.blob());
                    const anchor = document.createElement("a");
                    anchor.href = url;
                    anchor.download = "公开附件";
                    anchor.click();
                    setTimeout(() => URL.revokeObjectURL(url), 1000);
                  } catch (error) {
                    errorToast(error);
                  }
                }}
              >
                {children}
              </button>
            ) : (
              <a
                href={safeUrl(href)}
                target={href?.startsWith("#") ? undefined : "_blank"}
                rel="noreferrer"
              >
                {children}
              </a>
            ),
          img: ({ src, alt }) => (
            <LocalImage
              src={typeof src === "string" ? src : undefined}
              format={typeof src === "string" ? images?.[src] : undefined}
              alt={alt}
            />
          ),
          table: ({ children }) => (
            <div className="table-scroll">
              <table>{children}</table>
            </div>
          ),
          pre: ({ children }) => (
            <div className="code-block">
              <pre>{children}</pre>
            </div>
          ),
          code: ({ className, children, ...props }) => {
            const text = plainText(children).replace(/\n$/, "");
            if (className?.includes("language-mermaid"))
              return <Mermaid code={text} />;
            return (
              <>
                <code className={className} {...props}>
                  {children}
                </code>
                {className?.includes("language-") && <CopyButton text={text} />}
              </>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
