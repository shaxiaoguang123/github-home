import { lazy } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Archive as ArchiveIcon, ArrowLeft } from "lucide-react";
import { api, post } from "../lib/api";
import { errorToast } from "../lib/store";
import { Button, PageHead, Loading, ErrorState, Empty } from "../components/ui";
import { Markdown } from "../components/markdown/Deferred";
import type { Run, RunList } from "./researchTypes";
const LegacyResearch = lazy(() => import("./Research"));
export default function Archive() {
  const [p, set] = useSearchParams(),
    go = useNavigate(),
    id = Number(p.get("run")),
    offset = Math.max(0, Number(p.get("offset")) || 0);
  function archiveLocation(nextOffset = offset, runId?: number) {
    const search = new URLSearchParams(p);
    if (runId) search.set("run", String(runId));
    else search.delete("run");
    if (nextOffset) search.set("offset", String(nextOffset));
    else search.delete("offset");
    return "/workspace/research" + (search.size ? "?" + search : "");
  }
  const list = useQuery({
    queryKey: ["archive", offset],
    queryFn: () =>
      api<RunList & { legacy_workspace?: boolean }>(
        "/research?offset=" + offset,
      ),
  });
  const detail = useQuery({
    queryKey: ["archive-run", id],
    queryFn: () => api<Run>("/research/" + id),
    enabled: !!id,
  });
  if (list.data?.legacy_workspace) return <LegacyResearch />;
  const q = id ? detail : list;
  if (q.isError) return <ErrorState error={q.error} />;
  if (q.isLoading) return <Loading />;
  const r = detail.data;
  if (r)
    return (
      <>
        <Button asChild variant="ghost">
          <Link to={archiveLocation()}>
            <ArrowLeft size={16} /> 返回归档
          </Link>
        </Button>
        <PageHead title={r.question} />
        <Button
          onClick={() => {
            const a = document.createElement("a");
            a.href = URL.createObjectURL(
              new Blob(
                [
                  JSON.stringify(
                    {
                      question: r.question,
                      plan: r.plan,
                      report: r.report,
                      sources: r.sources,
                    },
                    null,
                    2,
                  ),
                ],
                { type: "application/json" },
              ),
            );
            a.download = "archive-" + id + ".json";
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 1000);
          }}
        >
          导出报告和来源
        </Button>
        {r.report?.markdown && (
          <Button
            onClick={async () => {
              try {
                const n = await post<{ id: number }>(
                  "/research/" + id + "/save",
                  { expected_version: r.version },
                );
                go("/workspace/editor/" + n.id);
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            {r.note_id ? "打开笔记" : "转为私有笔记"}
          </Button>
        )}
        <Markdown content={r.report?.markdown || r.plan.join("\n\n")} />
        {r.sources.map((s) => (
          <details key={s.id}>
            <summary>
              #{s.id} {s.title}
            </summary>
            <p>{s.locator}</p>
            <pre style={{ whiteSpace: "pre-wrap" }}>{s.body}</pre>
          </details>
        ))}
      </>
    );
  return (
    <>
      <PageHead
        title="历史研究归档"
        description="保留旧版研究记录与来源，可阅读、导出或转为私有笔记。"
        actions={
          <Button asChild variant="secondary">
            <Link to="/workspace/settings">
              <ArrowLeft size={16} /> 返回设置
            </Link>
          </Button>
        }
      />
      {list.data?.items.map((r) => (
        <p key={r.id}>
          <Link to={archiveLocation(offset, r.id)}>{r.question}</Link>
        </p>
      ))}
      {!list.data?.items.length && (
        <Empty
          icon={<ArchiveIcon size={28} />}
          title={offset ? "这一页没有历史记录" : "暂无历史研究记录"}
          description="旧版研究任务会保存在这里。新的学习内容可以继续在笔记、题库和面试回顾中整理。"
          action={
            offset ? (
              <Button asChild variant="secondary">
                <Link to={archiveLocation(0)}>返回归档首页</Link>
              </Button>
            ) : undefined
          }
        />
      )}
      {(!!list.data?.items.length || offset > 0) && (
        <nav className="pagination" aria-label="历史归档分页">
          <Button
            variant="ghost"
            disabled={!offset}
            onClick={() => {
              const search = new URLSearchParams(p);
              search.set("offset", String(Math.max(0, offset - 30)));
              set(search);
            }}
          >
            上一页
          </Button>
          <span>第 {Math.floor(offset / 30) + 1} 页</span>
          <Button
            variant="ghost"
            disabled={list.data?.items.length !== 30}
            onClick={() => {
              const search = new URLSearchParams(p);
              search.set("offset", String(offset + 30));
              set(search);
            }}
          >
            下一页
          </Button>
        </nav>
      )}
    </>
  );
}
