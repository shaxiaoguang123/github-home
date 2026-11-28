import {
  useEffect,
  useState,
  useId,
  isValidElement,
  type ReactNode,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import rehypeHighlight from "rehype-highlight";
import { Copy, Check, ExternalLink } from "lucide-react";
import { Modal, IconButton } from "../ui";
import { safeUrl } from "../../lib/hooks";
import "katex/dist/katex.min.css";
const schema = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [
      ...(defaultSchema.attributes?.code || []),
      ["className", /^language-./, "math-inline", "math-display"],
    ],
  },
};
export function plainText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(plainText).join("");
  if (isValidElement(node))
    return plainText((node.props as { children?: ReactNode }).children);
  return "";
}
export const headingId = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .trim()
    .replace(/\s+/g, "-");
export function Mermaid({ code }: { code: string }) {
  const id = useId().replace(/:/g, "");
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
          theme: "neutral",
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
  }, [code, id]);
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
function LocalImage({ src, alt }: { src?: string; alt?: string }) {
  const [open, setOpen] = useState(false);
  if (!src) return null;
  const local = src.startsWith("/api/files/") || src.startsWith("/api/import/");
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
  return (
    <>
      <button
        className="markdown-image"
        onClick={() => setOpen(true)}
        aria-label="放大图片"
      >
        <img src={src} alt={alt || "附件图片"} loading="lazy" />
      </button>
      <Modal open={open} onOpenChange={setOpen} title={alt || "图片"} wide>
        <img className="lightbox-image" src={src} alt={alt || "附件图片"} />
      </Modal>
    </>
  );
}
export function Markdown({
  content = "",
  toc = false,
}: {
  content?: string;
  toc?: boolean;
}) {
  const headings = content
    .split("\n")
    .filter((l) => /^#{1,3} /.test(l))
    .map((l) => ({
      text: l.replace(/^#+\s/, ""),
      depth: l.match(/^#+/)![0].length,
    }));
  return (
    <div className={toc ? "reading-layout" : ""}>
      <div className="prose">
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkMath]}
          rehypePlugins={[
            [rehypeSanitize, schema],
            rehypeKatex,
            rehypeHighlight,
          ]}
          components={{
            h1: ({ children }) => (
              <h1 id={headingId(plainText(children))}>{children}</h1>
            ),
            h2: ({ children }) => (
              <h2 id={headingId(plainText(children))}>{children}</h2>
            ),
            h3: ({ children }) => (
              <h3 id={headingId(plainText(children))}>{children}</h3>
            ),
            a: ({ href, children }) => (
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
                  {className?.includes("language-") && (
                    <CopyButton text={text} />
                  )}
                </>
              );
            },
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
      {toc && headings.length > 0 && (
        <aside className="article-toc">
          <span className="eyebrow">ON THIS PAGE</span>
          {headings.map((h, i) => (
            <a
              key={i}
              href={"#" + headingId(h.text)}
              style={{ paddingLeft: (h.depth - 1) * 12 }}
            >
              {h.text}
            </a>
          ))}
        </aside>
      )}
    </div>
  );
}
