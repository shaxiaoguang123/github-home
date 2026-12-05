import { lazy } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, post } from "../lib/api";
import { errorToast } from "../lib/store";
import { Button, PageHead, Loading, ErrorState } from "../components/ui";
import { Markdown } from "../components/markdown/Deferred";
import type { Run, RunList } from "./researchTypes";
const LegacyResearch = lazy(() => import("./Research"));
export default function Archive() {
  const [p, set] = useSearchParams(),
    go = useNavigate(),
    id = Number(p.get("run")),
    offset = Math.max(0, Number(p.get("offset")) || 0);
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
        <Link to="/workspace/research">返回归档</Link>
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
      <PageHead title="历史研究归档" />
      {list.data?.items.map((r) => (
        <p key={r.id}>
          <Link to={"?run=" + r.id}>{r.question}</Link>
        </p>
      ))}
      {!list.data?.items.length && <p>暂无记录</p>}
      <Button
        disabled={!offset}
        onClick={() => set({ offset: String(offset - 30) })}
      >
        上一页
      </Button>
      <Button
        disabled={list.data?.items.length !== 30}
        onClick={() => set({ offset: String(offset + 30) })}
      >
        下一页
      </Button>
    </>
  );
}
