import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import { Button, ErrorState, Field, Loading, Modal } from "../components/ui";
import { api, post } from "../lib/api";
import { dateLabel } from "../lib/hooks";
import { toast } from "../lib/store";
import {
  sourceText,
  type Source,
  type Candidate,
  type Finding,
  type ResearchAction,
} from "./researchTypes";

export function AddSource({
  base,
  hosts,
  web,
  busy,
  act,
}: {
  base: string;
  hosts: string[];
  web: boolean;
  busy: boolean;
  act: ResearchAction;
}) {
  const [mode, setMode] = useState("library"),
    [query, setQuery] = useState(""),
    [search, setSearch] = useState(""),
    [title, setTitle] = useState(""),
    [body, setBody] = useState(""),
    [url, setUrl] = useState("");
  const hits = useQuery({
    queryKey: ["research", "library", search],
    queryFn: () =>
      api<{ items: Candidate[] }>(
        "/research/library?q=" + encodeURIComponent(search),
      ),
    enabled: !!search && mode === "library",
  });
  return (
    <div className="rs-add">
      <Field label="资料来源">
        <select
          value={mode}
          onChange={(e) => {
            setMode(e.target.value);
            setQuery("");
            setSearch("");
          }}
        >
          <option value="library">检索我的资料</option>
          <option value="excerpt">粘贴摘录</option>
          <option value="crossref">检索论文（Crossref）</option>
          <option value="official">读取官方文档</option>
          {web && <option value="web">检索网页摘要</option>}
        </select>
      </Field>
      {mode === "library" ? (
        <>
          <form
            className="rs-search"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(query.trim());
            }}
          >
            <Field label="资料关键词">
              <input
                value={query}
                maxLength={160}
                onChange={(e) => setQuery(e.target.value)}
              />
            </Field>
            <Button type="submit" variant="secondary" disabled={!query.trim()}>
              本地检索
            </Button>
          </form>
          {search &&
            (hits.isFetching ? (
              <Loading />
            ) : hits.isError ? (
              <ErrorState
                error={hits.error}
                retry={() => void hits.refetch()}
              />
            ) : hits.data?.items.length ? (
              <div className="rs-hits">
                {hits.data.items.map((h) => (
                  <article key={h.kind + h.object_id}>
                    <strong>{h.title}</strong>
                    <p>{h.text.slice(0, 220)}</p>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      onClick={() =>
                        act(async () => {
                          const {
                            kind,
                            object_id,
                            version_label,
                            offset,
                            digest,
                          } = h;
                          await post(base + "/sources/library", {
                            kind,
                            object_id,
                            version_label,
                            offset,
                            digest,
                          });
                          toast("已保留该版本的片段");
                        })
                      }
                    >
                      加入来源
                    </Button>
                  </article>
                ))}
              </div>
            ) : (
              <p className="rs-meta">没有找到匹配的资料。</p>
            ))}
        </>
      ) : mode === "excerpt" ? (
        <form
          className="rs-form"
          onSubmit={(e) => {
            e.preventDefault();
            void act(async () => {
              await post(base + "/sources/excerpt", {
                title: title.trim(),
                body,
              });
              setTitle("");
              setBody("");
            });
          }}
        >
          <Field label="摘录标题">
            <input
              required
              value={title}
              maxLength={360}
              onChange={(e) => setTitle(e.target.value)}
            />
          </Field>
          <Field label="摘录原文">
            <textarea
              required
              rows={4}
              value={body}
              maxLength={3200}
              onChange={(e) => setBody(e.target.value)}
            />
          </Field>
          <Button
            type="submit"
            variant="secondary"
            disabled={busy || !title.trim() || !body.trim()}
          >
            加入摘录
          </Button>
        </form>
      ) : (
        <form
          className="rs-form"
          onSubmit={(e) => {
            e.preventDefault();
            void act(async () => {
              const result = await post<{ items: Source[] }>(
                base + "/discover",
                {
                  provider: mode,
                  query: query.trim(),
                  url: mode === "official" ? url.trim() : "",
                  network_confirmed: true,
                },
              );
              toast(
                result.items.length
                  ? `取得 ${result.items.length} 份来源`
                  : "没有检索到可用的资料",
              );
            });
          }}
        >
          {mode === "official" && (
            <Field label="官方文档地址" hint={"支持 " + hosts.join("、")}>
              <input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
            </Field>
          )}
          <Field
            label={mode === "official" ? "定位关键词" : "联网检索词"}
            hint={
              mode === "crossref"
                ? "仅检索词发送给 Crossref，返回书目信息或已有摘要。"
                : mode === "web"
                  ? "检索词将发送到已配置的网页搜索服务。"
                  : "只访问指定文档，关键词用于本地定位。"
            }
          >
            <input
              value={query}
              required
              maxLength={360}
              onChange={(e) => setQuery(e.target.value)}
            />
          </Field>
          <Button
            type="submit"
            variant="secondary"
            disabled={
              busy || !query.trim() || (mode === "official" && !url.trim())
            }
          >
            {mode === "official" ? "联网读取文档" : "发送检索词"}
          </Button>
        </form>
      )}
    </div>
  );
}

export function SourceSheet({
  view,
  close,
}: {
  view: { s: Source; f?: Finding } | null;
  close: () => void;
}) {
  const s = view?.s,
    f = view?.f;
  const mark = useRef<HTMLElement>(null);
  useEffect(() => {
    if (f) mark.current?.scrollIntoView({ block: "nearest" });
  }, [f]);
  const chars = Array.from(s?.body || "");
  const matches =
    f &&
    s &&
    f.digest === s.digest &&
    f.start >= 0 &&
    f.end <= chars.length &&
    chars.slice(f.start, f.end).join("") === f.quote;
  return (
    <Modal
      open={!!view}
      onOpenChange={(open) => !open && close()}
      title={s?.title || "来源原文"}
      wide
    >
      {s && (
        <div className="rs-reader">
          <p className="rs-meta">
            {sourceText[s.kind] || s.kind} · {dateLabel(s.created_at, true)}
          </p>
          {f && (
            <>
              <h3>{f.statement}</h3>
              <p className="rs-meta">
                {f.id} ·{" "}
                {
                  {
                    supports: "支持",
                    qualifies: "限定",
                    contradicts: "相反证据",
                  }[f.relation]
                }{" "}
                · {f.subquestion}
              </p>
            </>
          )}
          {f && !matches && (
            <p className="form-error">引文与已保存来源不一致，请核查原文。</p>
          )}
          <pre className="rs-quote">
            {matches && f ? (
              <>
                {chars.slice(0, f.start).join("")}
                <mark ref={mark}>{chars.slice(f.start, f.end).join("")}</mark>
                {chars.slice(f.end).join("")}
              </>
            ) : (
              s.body
            )}
          </pre>
          {s.content_id && (
            <Link to={`/workspace/editor/${s.content_id}`}>查看本地资料</Link>
          )}
          {["official", "crossref", "web_snippet"].includes(s.kind) &&
            s.locator.startsWith("https://") && (
              <a href={s.locator} target="_blank" rel="noreferrer">
                访问来源页面 <ArrowUpRight size={14} />
              </a>
            )}
          <details>
            <summary>核对快照</summary>
            <p>
              版本 {s.version_label} · 片段起点 {s.offset}
            </p>
            <code>{s.digest}</code>
          </details>
        </div>
      )}
    </Modal>
  );
}
