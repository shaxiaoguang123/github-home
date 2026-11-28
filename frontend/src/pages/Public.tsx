import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { motion, useReducedMotion } from "motion/react";
import { useUI } from "../lib/store";
import {
  BookOpen,
  Code2,
  Feather,
  Search,
  ExternalLink,
  Clock,
  FolderOpen,
  GitBranch,
} from "lucide-react";
import { api, params } from "../lib/api";
import { useDebounce, dateLabel, safeUrl } from "../lib/hooks";
import {
  kindLabels,
  kindModules,
  publicPaths,
  type Kind,
  type Content,
  type PageResult,
  type Settings,
} from "../lib/types";
import {
  Button,
  Empty,
  Loading,
  ErrorState,
  Badge,
  PageHead,
} from "../components/ui";
import { Reveal, TextReveal, Magnetic } from "../components/motion";
import { Markdown } from "../components/markdown/Renderer";
function PaperArt() {
  const reduced = useReducedMotion();
  const low = useUI((s) => s.motion) === "low";
  return (
    <div className="paper-art" aria-hidden="true">
      <div className="art-caption">A SPACE FOR CURIOUS MINDS</div>
      <motion.div
        className="paper-back"
        animate={reduced || low ? { rotate: -8 } : { rotate: [-9, -7, -9] }}
        transition={{ duration: 12, repeat: Infinity, ease: "easeInOut" }}
      />
      <motion.div
        className="paper-front"
        animate={
          reduced || low
            ? { y: 0, rotate: 5 }
            : { y: [0, -7, 0], rotate: [5, 4, 5] }
        }
        transition={{ duration: 9, repeat: Infinity, ease: "easeInOut" }}
      >
        <div className="paper-top">
          <span>FIELD NOTES</span>
          <Feather size={19} />
        </div>
        <svg viewBox="0 0 320 260" className="paper-drawing">
          <defs>
            <pattern
              id="paper-grid"
              width="20"
              height="20"
              patternUnits="userSpaceOnUse"
            >
              <circle cx="1" cy="1" r=".8" fill="currentColor" opacity=".18" />
            </pattern>
          </defs>
          <rect width="320" height="260" fill="url(#paper-grid)" />
          <motion.path
            d="M80 180 C80 120 150 110 157 70 C167 110 235 130 230 185 C207 216 103 220 80 180 Z M157 72 L155 206 M155 147 L105 118 M155 175 L203 137 M107 218 Q163 233 217 217"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            initial={reduced || low ? false : { pathLength: 0 }}
            animate={{ pathLength: 1 }}
            transition={{ duration: 2, delay: 0.6 }}
          />
          <circle cx="157" cy="66" r="6" fill="currentColor" opacity=".7" />
          <circle cx="106" cy="118" r="4" fill="currentColor" />
          <circle cx="203" cy="137" r="4" fill="currentColor" />
        </svg>
        <p>
          Small notes.
          <br />
          <em>Growing ideas.</em>
        </p>
        <div className="paper-bottom">
          <span>THINK · BUILD · REFLECT</span>
          <span>↗</span>
        </div>
      </motion.div>
      <motion.span
        className="art-sticker"
        initial={reduced || low ? false : { scale: 0, rotate: -30 }}
        animate={{ scale: 1, rotate: -15 }}
        transition={{ delay: 0.8, type: "spring" }}
      >
        好奇心
        <br />
        持续生长
      </motion.span>
      <span className="art-code">{"{ learn, build, repeat }"}</span>
    </div>
  );
}
export function HomePage() {
  const { data: s = {} } = useQuery<Settings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  const { data } = useQuery<PageResult<Content>>({
    queryKey: ["home-content"],
    queryFn: () => api("/public/content?page_size=12&sort=updated_at"),
  });
  const items = data?.items || [],
    projects = items.filter((i) => i.kind === "project").slice(0, 3);
  const homeOrder = s.home_modules || [
    "intro",
    "projects",
    "articles",
    "notes",
  ];
  const heroLines = (s.hero_title || "保持好奇，\n持续构建。").split("\n");
  if (s.modules?.home === false)
    return (
      <div className="public-container">
        <Empty title="个人主页暂未公开" />
      </div>
    );
  return (
    <div className="home" style={{ display: "flex", flexDirection: "column" }}>
      {homeOrder.includes("intro") && (
        <section
          className="hero"
          style={{ order: homeOrder.indexOf("intro") * 10 }}
        >
          <div className="hero-copy">
            <Reveal>
              <div className="hero-kicker">
                <span className="tiny-leaf">✳</span>
                {s.nickname
                  ? `${s.nickname} 的数字花园`
                  : "PERSONAL KNOWLEDGE GARDEN"}
              </div>
            </Reveal>
            <h1>
              <TextReveal text={heroLines[0]} />
              {heroLines.length > 1 && (
                <>
                  <br />
                  <span className="hero-italic">
                    <TextReveal text={heroLines.slice(1).join(" ")} />
                    <svg viewBox="0 0 510 27" preserveAspectRatio="none">
                      <motion.path
                        d="M3 17 C100 5 202 11 306 10 S439 9 505 16 M72 25 Q261 16 457 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="3"
                        strokeLinecap="round"
                        initial={{ pathLength: 0 }}
                        animate={{ pathLength: 1 }}
                        transition={{ duration: 1, delay: 0.9 }}
                      />
                    </svg>
                  </span>
                </>
              )}
            </h1>
            <Reveal delay={0.2}>
              <p className="hero-description">
                {s.hero_subtitle ||
                  "记录学习中的思考，整理技术中的脉络。\n让每一个小小的发现，成为下一次出发的起点。"}
              </p>
            </Reveal>
            <Reveal delay={0.3}>
              <div className="hero-actions">
                {s.modules?.notes !== false && (
                  <Magnetic>
                    <Button asChild>
                      <Link to="/notes">
                        <BookOpen size={17} />
                        探索我的笔记
                      </Link>
                    </Button>
                  </Magnetic>
                )}
                {s.modules?.about !== false && (
                  <Link className="text-link" to="/about">
                    认识一下
                  </Link>
                )}
              </div>
            </Reveal>
            <Reveal delay={0.4}>
              <div className="hero-footnote">
                <span className="small-rule" />
                <span>LEARNING IN PUBLIC. THINKING IN DEPTH.</span>
              </div>
            </Reveal>
          </div>
          <PaperArt />
        </section>
      )}
      <section
        className="home-index"
        style={{
          order: homeOrder.includes("intro")
            ? homeOrder.indexOf("intro") * 10 + 1
            : -1,
        }}
      >
        <span className="eyebrow">THE THINGS I KEEP</span>
        <div className="interest-line">
          <span>知识与思考</span>
          <i>✳</i>
          <span>项目与实践</span>
          <i>✳</i>
          <span>记录与生长</span>
        </div>
      </section>
      {s.modules?.projects !== false && homeOrder.includes("projects") && (
        <section
          className="home-section"
          style={{ order: homeOrder.indexOf("projects") * 10 }}
        >
          <Reveal>
            <div className="section-heading">
              <div>
                <span className="eyebrow">SELECTED WORK</span>
                <h2>想法，落地之后。</h2>
              </div>
              <Link className="text-link" to="/projects">
                全部项目
              </Link>
            </div>
          </Reveal>
          {projects.length ? (
            <div className="project-grid">
              {projects.map((p, i) => (
                <Reveal delay={i * 0.08} key={p.id}>
                  <Link className="project-card" to={`/projects/${p.id}`}>
                    <div className={`project-visual project-visual-${i % 3}`}>
                      {p.extra?.cover?.startsWith("/api/") ? (
                        <img src={p.extra.cover} alt="项目封面" />
                      ) : (
                        <>
                          <span className="project-visual-label">
                            {p.extra?.project_status || "PROJECT NOTE"}
                          </span>
                          <div className="project-line-art">
                            <Code2 size={70} strokeWidth={0.8} />
                            <div />
                            <div />
                          </div>
                          <span className="project-visual-type">
                            {(p.extra?.tech_stack || p.tags || [])
                              .slice(0, 3)
                              .join(" / ")}
                          </span>
                        </>
                      )}
                    </div>
                    <div className="project-card-content">
                      <h3>{p.title}</h3>
                      <p>{p.body.replace(/[#*`]/g, "").slice(0, 90)}</p>
                      <div className="tag-list">
                        {p.tags?.slice(0, 3).map((t) => (
                          <Badge key={t}>{t}</Badge>
                        ))}
                      </div>
                    </div>
                  </Link>
                </Reveal>
              ))}
            </div>
          ) : (
            <div className="editorial-empty">
              <FolderOpen size={28} />
              <div>
                <h3>让作品慢慢长出来。</h3>
                <p>公开项目会出现在这里，每一次动手都值得记录。</p>
              </div>
              <Link to="/workspace/new/project">记录一个项目</Link>
            </div>
          )}
        </section>
      )}
      {homeOrder
        .filter(
          (key) =>
            ["articles", "notes"].includes(key) && s.modules?.[key] !== false,
        )
        .map((key) => (
          <section
            key={key}
            className="home-section journal-section"
            style={{ order: homeOrder.indexOf(key) * 10 }}
          >
            <div className="journal-intro">
              <span className="eyebrow">
                {key === "articles" ? "LATEST WRITING" : "FIELD NOTES"}
              </span>
              <h2>
                {key === "articles" ? "写下来，" : "理清楚，"}
                <br />
                <em>{key === "articles" ? "才更清晰。" : "再往前走。"}</em>
              </h2>
              <p>
                {key === "articles"
                  ? "一些技术思考，一些学习路上的回声。"
                  : "把零散的知识，织成自己的脉络。"}
              </p>
              <Link
                className="text-link"
                to={key === "articles" ? "/blog" : "/notes"}
              >
                翻阅全部{key === "articles" ? "文字" : "笔记"}
              </Link>
            </div>
            <div className="journal-list">
              {items.filter(
                (n) => n.kind === (key === "articles" ? "article" : "note"),
              ).length ? (
                items
                  .filter(
                    (n) => n.kind === (key === "articles" ? "article" : "note"),
                  )
                  .slice(0, 4)
                  .map((n, i) => (
                    <Link
                      className="journal-row"
                      key={n.id}
                      to={`/${publicPaths[n.kind]}/${n.id}`}
                    >
                      <span className="journal-index">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                      <div>
                        <div className="journal-meta">
                          {kindLabels[n.kind]}
                          <span>·</span>
                          {dateLabel(n.created_at)}
                        </div>
                        <h3>{n.title}</h3>
                        <p>{n.body.replace(/[#*`]/g, "").slice(0, 85)}</p>
                      </div>
                      <BookOpen size={19} />
                    </Link>
                  ))
              ) : (
                <div className="editorial-empty">
                  <Feather size={28} />
                  <div>
                    <h3>这里等待第一篇文字。</h3>
                    <p>从一个问题，或一次新的理解开始。</p>
                  </div>
                </div>
              )}
            </div>
          </section>
        ))}
      <section className="home-bottom" style={{ order: 999 }}>
        <div className="big-asterisk">✳</div>
        <span className="eyebrow">A LITTLE MORE EVERY DAY</span>
        <h2>
          学习，是一场
          <br />
          <em>没有终点的探索。</em>
        </h2>
        <p>把答案变成理解，把计划变成行动。</p>
        <Button asChild variant="secondary">
          <Link to="/workspace">进入学习工作台</Link>
        </Button>
      </section>
    </div>
  );
}
export function PublicList({ kind }: { kind: Kind }) {
  const { data: settings } = useQuery<Settings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  const [q, setQ] = useState(""),
    [page, setPage] = useState(1);
  const debounced = useDebounce(q);
  const query = useQuery<PageResult<Content>>({
    queryKey: ["public-content", kind, debounced, page],
    queryFn: () =>
      api(
        `/public/content?${params({ kind, q: debounced, page, page_size: 12 })}`,
      ),
  });
  if (settings?.modules?.[kindModules[kind]] === false)
    return (
      <div className="public-container">
        <Empty title="这个栏目暂未公开" />
      </div>
    );
  return (
    <div className="public-container">
      <PageHead
        eyebrow="THE DIGITAL GARDEN"
        title={settings?.page_titles?.[kindModules[kind]] || kindLabels[kind]}
        description={
          {
            article: "在表达中理解，在记录中生长。",
            note: "把分散的知识连接成自己的体系。",
            question: "从记住答案，到说清原理。",
            algorithm: "记录解题过程中的思路与发现。",
            interview: "经过整理、适合分享的面试经验。",
            project: "把想法做出来，把过程留下来。",
            page: "持续更新的个人页面。",
          }[kind]
        }
      />
      <div className="list-toolbar">
        <div className="search-field">
          <Search size={18} />
          <input
            value={q}
            aria-label="搜索内容"
            placeholder="搜索标题、标签或正文"
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
          />
        </div>
        <span className="muted">{query.data?.total || 0} 篇内容</span>
      </div>
      {query.isLoading ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} />
      ) : !query.data?.items.length ? (
        <Empty
          title="还没有公开内容"
          description="新的记录会慢慢出现在这里。"
        />
      ) : (
        <div
          className={
            kind === "project" ? "project-grid" : "public-article-list"
          }
        >
          {query.data.items.map((item, i) => (
            <Reveal key={item.id} delay={i * 0.03}>
              <Link
                className={
                  kind === "project"
                    ? "project-card public-project"
                    : "public-article"
                }
                to={`/${publicPaths[kind]}/${item.id}`}
              >
                <div className="article-list-meta">
                  <span>{dateLabel(item.created_at)}</span>
                  <span>{item.tags?.[0] || kindLabels[kind]}</span>
                </div>
                {kind === "project" && (
                  <div className="project-symbol">
                    <GitBranch size={52} strokeWidth={1} />
                  </div>
                )}
                <h2>{item.title}</h2>
                <p>{item.body.replace(/[#*`]/g, "").slice(0, 160)}</p>
                <div className="tag-list">
                  {item.tags?.map((t) => (
                    <Badge key={t}>{t}</Badge>
                  ))}
                </div>
              </Link>
            </Reveal>
          ))}
        </div>
      )}
      <div className="pagination">
        <Button
          variant="ghost"
          disabled={page === 1}
          onClick={() => setPage((p) => p - 1)}
        >
          上一页
        </Button>
        <span>{page}</span>
        <Button
          variant="ghost"
          disabled={page * 12 >= (query.data?.total || 0)}
          onClick={() => setPage((p) => p + 1)}
        >
          下一页
        </Button>
      </div>
    </div>
  );
}
export function PublicDetail() {
  const { id } = useParams();
  const query = useQuery<Content>({
    queryKey: ["public-detail", id],
    queryFn: () => api(`/public/content/${id}`),
  });
  const { data: related } = useQuery<PageResult<Content>>({
    queryKey: ["public-related", query.data?.kind],
    queryFn: () => api(`/public/content?kind=${query.data!.kind}&page_size=5`),
    enabled: !!query.data,
  });
  if (query.isLoading) return <Loading />;
  if (query.isError || !query.data)
    return (
      <div className="public-container">
        <Empty
          title="这篇内容暂时无法访问"
          description="它可能尚未公开，或所在模块已关闭。"
          action={
            <Button asChild variant="secondary">
              <Link to="/">回到首页</Link>
            </Button>
          }
        />
      </div>
    );
  const c = query.data;
  return (
    <article className="public-container article-detail">
      <Link className="back-link" to={`/${publicPaths[c.kind]}`}>
        返回{kindLabels[c.kind]}
      </Link>
      <div className="article-title">
        <div className="eyebrow">{kindLabels[c.kind]}</div>
        <h1>{c.title}</h1>
        <div className="article-meta">
          <span>{dateLabel(c.updated_at)}</span>
          <span>
            <Clock size={14} />
            {Math.max(1, Math.ceil(c.body.length / 400))} 分钟阅读
          </span>
          {c.tags?.map((t) => (
            <Badge key={t}>{t}</Badge>
          ))}
        </div>
      </div>
      <Markdown content={c.body} toc />
      {c.answer && (
        <section className="answer-section">
          <h2>参考答案</h2>
          <Markdown content={c.answer} />
        </section>
      )}
      {c.oral_answer && (
        <section className="answer-section">
          <h2>口述思路</h2>
          <Markdown content={c.oral_answer} />
        </section>
      )}
      {c.extra?.solutions?.map((s: any, i: number) => (
        <section className="answer-section" key={i}>
          <h2>{s.title || `解法 ${i + 1}`}</h2>
          <Markdown
            content={
              s.approach +
              "\n\n```" +
              (s.language || "cpp") +
              "\n" +
              s.code +
              "\n```"
            }
          />
          <p>
            时间复杂度 {s.time_complexity} · 空间复杂度 {s.space_complexity}
          </p>
        </section>
      ))}
      {c.kind === "project" && c.extra?.images?.length > 0 && (
        <div className="project-gallery">
          {c.extra.images
            .filter((u: string) => u.startsWith("/api/files/"))
            .map((url: string) => (
              <Markdown key={url} content={`![项目图片](${url})`} />
            ))}
        </div>
      )}
      {c.kind === "project" && (
        <div className="project-external">
          {safeUrl(c.extra.github_url) && (
            <Button asChild variant="secondary">
              <a href={c.extra.github_url} target="_blank" rel="noreferrer">
                GitHub 源码 <ExternalLink size={15} />
              </a>
            </Button>
          )}
          {safeUrl(c.extra.demo_url) && (
            <Button asChild>
              <a href={c.extra.demo_url} target="_blank" rel="noreferrer">
                在线体验 <ExternalLink size={15} />
              </a>
            </Button>
          )}
        </div>
      )}
      <div className="article-pagination">
        {(() => {
          const all = related?.items || [];
          const index = all.findIndex((n) => n.id === c.id);
          return (
            <>
              {index > 0 && (
                <Link to={`/${publicPaths[c.kind]}/${all[index - 1].id}`}>
                  上一篇 · {all[index - 1].title}
                </Link>
              )}
              {index >= 0 && index < all.length - 1 && (
                <Link to={`/${publicPaths[c.kind]}/${all[index + 1].id}`}>
                  下一篇 · {all[index + 1].title}
                </Link>
              )}
            </>
          );
        })()}
      </div>
      <div className="related-articles">
        <span className="eyebrow">CONTINUE EXPLORING</span>
        {related?.items
          .filter((n) => n.id !== c.id)
          .slice(0, 3)
          .map((n) => (
            <Link key={n.id} to={`/${publicPaths[n.kind]}/${n.id}`}>
              {n.title}
            </Link>
          ))}
      </div>
    </article>
  );
}
export function AboutPage() {
  const { data: s = {} } = useQuery<Settings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  if (s.modules?.about === false)
    return (
      <div className="public-container">
        <Empty title="关于页面暂未公开" />
      </div>
    );
  return (
    <div className="public-container about-page">
      <div className="eyebrow">A NOTE ABOUT ME</div>
      <h1>
        {s.page_titles?.about || (
          <>
            你好，
            <br />
            很高兴在这里遇见你。
          </>
        )}
      </h1>
      <div className="about-divider" />
      <div className="about-content">
        <div>
          <div className="avatar-large">
            {s.avatar?.startsWith("/api/") ? (
              <img src={s.avatar} alt="个人头像" />
            ) : (
              <Feather size={50} strokeWidth={1} />
            )}
          </div>
          <h2>{s.nickname || "留一点空间，给好奇心。"}</h2>
          <p>{s.bio || "个人介绍尚未填写，可在工作台的网站设置中添加。"}</p>
          {(s.skills || []).length > 0 && (
            <div className="tag-list">
              {(s.skills || []).map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
          )}
          {safeUrl(s.github) && (
            <a
              href={s.github}
              target="_blank"
              rel="noreferrer"
              className="text-link"
            >
              GitHub <ExternalLink size={14} />
            </a>
          )}
        </div>
        <div>
          <Markdown
            content={
              s.about ||
              "## 关于这个空间\n\n这里用来记录学习、整理知识、展示项目，也为每一次面试与新的挑战做好准备。\n\n所有内容都可以在个人工作台中编辑。"
            }
          />
          {Array.isArray(s.education)
            ? s.education.map((e: any, i: number) => (
                <div className="education-entry" key={i}>
                  <h3>
                    {typeof e === "string" ? e : e.school || e.title || ""}
                  </h3>
                  {typeof e === "object" && (
                    <>
                      <p>
                        {[e.degree, e.major, e.start, e.end]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                      <Markdown content={e.description || ""} />
                    </>
                  )}
                </div>
              ))
            : s.education && <Markdown content={String(s.education)} />}
          <div className="social-links">
            {s.social_links
              ?.filter((link) => safeUrl(link.url))
              .map((link, i) => (
                <a key={i} href={link.url} target="_blank" rel="noreferrer">
                  {link.label}
                  <ExternalLink size={14} />
                </a>
              ))}
            {s.contact && <span>{s.contact}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}
export function PublicPlans() {
  const { data: settings } = useQuery<Settings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  const q = useQuery({
    queryKey: ["public-plans"],
    queryFn: () => api("/public/plans"),
  });
  return (
    <div className="public-container">
      <PageHead
        title={settings?.page_titles?.plans || "学习路线"}
        eyebrow="LEARNING PATHS"
        description="把远处的目标，拆成今天可以迈出的步子。"
      />
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <Empty title="学习路线暂未公开" />
      ) : q.data?.items?.length ? (
        q.data.items.map((p: any) => (
          <section className="public-plan" key={p.id}>
            <h2>{p.title}</h2>
            <Markdown content={p.body} />
            <div className="progress-track">
              <span style={{ width: `${p.progress || 0}%` }} />
            </div>
            <p>{Math.round(p.progress || 0)}% 完成</p>
          </section>
        ))
      ) : (
        <Empty title="还没有公开的学习路线" />
      )}
    </div>
  );
}
export function PublicAnalytics() {
  const { data: settings } = useQuery<Settings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  const q = useQuery({
    queryKey: ["public-analytics"],
    queryFn: () => api("/public/analytics"),
  });
  return (
    <div className="public-container">
      <PageHead
        eyebrow="A GROWING COLLECTION"
        title={settings?.page_titles?.analytics || "公开的积累"}
        description="已经整理并公开分享的知识与作品。"
      />
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <Empty title="学习统计暂未公开" />
      ) : (
        <>
          <div className="public-stat-total">
            <strong>{q.data.published_contents}</strong>
            <span>篇公开记录</span>
          </div>
          <div className="public-collection-stats">
            {Object.entries(q.data.by_kind || {})
              .filter(
                ([kind]) =>
                  settings?.modules?.[kindModules[kind as Kind]] !== false,
              )
              .map(([kind, count]) => (
                <Link key={kind} to={`/${publicPaths[kind as Kind]}`}>
                  <span>{kindLabels[kind as Kind]}</span>
                  <strong>{Number(count)}</strong>
                </Link>
              ))}
          </div>
        </>
      )}
    </div>
  );
}
export function NotFound() {
  return (
    <div className="public-container not-found">
      <span className="eyebrow">404 · A MISSING PAGE</span>
      <h1>
        这一页，
        <br />
        <em>还没有写下。</em>
      </h1>
      <p>可能走错了方向，也可能有新的发现正在等待。</p>
      <Button asChild>
        <Link to="/">回到首页</Link>
      </Button>
    </div>
  );
}
