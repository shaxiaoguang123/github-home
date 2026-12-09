import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ExternalLink } from "lucide-react";
import { Markdown } from "./markdown/Deferred";
import { safeUrl } from "../lib/hooks";
import type { Content } from "../lib/types";
import "./ContentReading.css";

export type ReadingContent = Pick<
  Content,
  | "title"
  | "kind"
  | "body"
  | "extra"
  | "answer"
  | "oral_answer"
  | "explanation"
  | "followups"
  | "code"
  | "is_published_summary"
>;

function text(value: unknown) {
  return typeof value === "string" ? value : "";
}
function list(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((x): x is string => typeof x === "string" && !!x.trim())
    : text(value).trim()
      ? [text(value)]
      : [];
}
function Section({ title, body }: { title: string; body: unknown }) {
  return text(body).trim() ? (
    <section className="read-section">
      <h2>{title}</h2>
      <Markdown content={text(body)} />
    </section>
  ) : null;
}
function SiteLink({ url, children }: { url: unknown; children: string }) {
  const href = safeUrl(text(url));
  return href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {children} <ExternalLink size={14} />
    </a>
  ) : null;
}

function Blog({
  body,
  title,
  extra,
}: Pick<ReadingContent, "body" | "title" | "extra">) {
  const article = useRef<HTMLDivElement>(null);
  const meter = useRef<HTMLProgressElement>(null);
  useEffect(() => {
    const el = article.current;
    const bar = meter.current;
    if (!el || !bar) return;
    function update() {
      if (!el || !bar) return;
      const { top, height } = el.getBoundingClientRect();
      bar.value = Math.max(
        0,
        Math.min(1, (window.innerHeight - top) / Math.max(height, 1)),
      );
    }
    const observer = new ResizeObserver(update);
    observer.observe(el);
    window.addEventListener("scroll", update, { passive: true, capture: true });
    window.addEventListener("resize", update);
    update();
    return () => {
      observer.disconnect();
      window.removeEventListener("scroll", update, true);
      window.removeEventListener("resize", update);
    };
  }, []);
  return (
    <div ref={article} className="blog-manuscript">
      <progress aria-label="阅读进度" ref={meter} value={0} max={1} />
      <Markdown
        images={extra.image_layout}
        content={body}
        documentTitle={title}
        toc
      />
    </div>
  );
}

function Project({ body, extra }: ReadingContent) {
  const stack = list(extra.tech_stack);
  const cover = /^\/api\/files\/\d+\/download$/.test(text(extra.cover))
    ? text(extra.cover)
    : "";
  return (
    <div className="project-brief">
      <aside aria-label="项目档案" className="project-facts">
        <h2>项目档案</h2>
        {text(extra.project_status) && <p>{text(extra.project_status)}</p>}
        {!!stack.length && (
          <dl>
            <dt>技术栈</dt>
            <dd>{stack.join(" · ")}</dd>
          </dl>
        )}
        <SiteLink url={extra.github_url}>GitHub 源码</SiteLink>
        <SiteLink url={extra.demo_url}>在线体验</SiteLink>
      </aside>
      <div>
        {cover && (
          <div className="project-cover">
            <Markdown content={`![项目封面](${cover})`} />
          </div>
        )}
        {text(extra.summary) && (
          <p className="project-summary">{text(extra.summary)}</p>
        )}
        <Markdown images={extra.image_layout} content={body} />
        {list(extra.images)
          .filter((u) => u !== cover && /^\/api\/files\/\d+\/download$/.test(u))
          .map((url, i) => (
            <Markdown key={url + i} content={`![项目截图 ${i + 1}](${url})`} />
          ))}
      </div>
    </div>
  );
}

function Algorithm({ body, code, extra }: ReadingContent) {
  const solutions: Record<string, unknown>[] = Array.isArray(extra.solutions)
    ? extra.solutions.filter(
        (s: unknown) => s && typeof s === "object" && !Array.isArray(s),
      )
    : [];
  if (
    !solutions.length &&
    (code || extra.approach || extra.time_complexity || extra.space_complexity)
  )
    solutions.push({ ...extra, code });
  return (
    <div className="algorithm-sheet">
      <div className="read-section">
        <div className="read-section-head">
          <h2>
            题干
            {text(extra.problem_number) && ` · ${text(extra.problem_number)}`}
          </h2>
          <SiteLink url={extra.problem_url}>前往原题练习</SiteLink>
        </div>
        <Markdown images={extra.image_layout} content={body} />
      </div>
      <Section title="边界条件" body={extra.boundaries} />
      {solutions.map((s, i) => (
        <details key={i} className="algorithm-solution">
          <summary>{text(s.title) || `解法 ${i + 1}`}</summary>
          <Markdown content={text(s.approach)} />
          {text(s.code) && (
            <div className="solution-code">
              <span>{text(s.language) || "代码"}</span>
              <pre>
                <code>{text(s.code)}</code>
              </pre>
            </div>
          )}
          <dl className="complexities">
            {[
              ["时间复杂度", s.time_complexity || extra.time_complexity],
              ["空间复杂度", s.space_complexity || extra.space_complexity],
            ].map(
              ([label, v]) =>
                text(v) && (
                  <div key={text(label)}>
                    <dt>{text(label)}</dt>
                    <dd>{text(v)}</dd>
                  </div>
                ),
            )}
          </dl>
        </details>
      ))}
    </div>
  );
}

export function ContentReading({
  content: c,
  privateView = false,
}: {
  content: ReadingContent;
  privateView?: boolean;
}) {
  switch (c.kind) {
    case "article":
      return <Blog extra={c.extra} body={c.body} title={c.title} />;
    case "project":
      return <Project {...c} />;
    case "algorithm":
      return <Algorithm {...c} />;
    case "interview":
      return (
        <div className="interview-transcript">
          <Section
            title={
              privateView && !c.is_published_summary ? "面试记录" : "面试复盘"
            }
            body={c.body}
          />
          {privateView &&
            !c.is_published_summary &&
            [
              ["实际提问", "questions"],
              ["我的回答", "my_answers"],
              ["后续追问", "followups"],
              ["未回答的问题", "unanswered"],
              ["面试反馈", "feedback"],
              ["技术薄弱点", "weaknesses"],
              ["个人感悟", "insights"],
              ["后续改进计划", "next_steps"],
            ].map(([title, key]) => (
              <Section key={key} title={title} body={c.extra[key]} />
            ))}
        </div>
      );
    case "question":
      return (
        <div className="question-reading">
          <Markdown content={c.body} />
          {[
            ["参考答案", c.answer],
            ["口述思路", c.oral_answer],
            ["解析", c.explanation],
            ["追问", c.followups],
          ].map(([title, body]) => (
            <Section key={title} title={title!} body={body} />
          ))}
          {c.code && (
            <pre className="solution-code">
              <code>{c.code}</code>
            </pre>
          )}
        </div>
      );
    case "note":
      return (
        <div className="technical-manuscript">
          {privateView && Number.isSafeInteger(c.extra.research_run_id) && (
            <Link
              className="research-origin"
              to={`/workspace/research?run=${c.extra.research_run_id}`}
            >
              查看研究来源、证据与执行记录 →
            </Link>
          )}
          <Markdown
            images={c.extra.image_layout}
            content={c.body}
            documentTitle={c.title}
            toc
          />
        </div>
      );
    default:
      return (
        <Markdown
          images={c.extra.image_layout}
          content={c.body}
          documentTitle={c.title}
          toc
        />
      );
  }
}
