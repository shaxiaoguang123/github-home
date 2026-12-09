import { useEffect } from "react";
import { Link, useParams, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, patch, refresh, download } from "../lib/api";
import { errorToast, useUI } from "../lib/store";
import { Button, Loading, ErrorState } from "../components/ui";
import { ExistingFormat } from "../components/FormatReview";
import { QuestionReader } from "../components/QuestionReader";
import { collectionBack, withReturnTo } from "../lib/collectionRoute";
import type { Content } from "../lib/types";
export default function Question() {
  const { id } = useParams(),
    loc = useLocation(),
    { focus, setFocus } = useUI();
  useEffect(() => {
    setFocus(true);
    return () => setFocus(false);
  }, [setFocus]);
  const q = useQuery({
    queryKey: ["question", id],
    queryFn: () => api<Content>("/content/" + id),
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const item = q.data;
  if (item.kind !== "question") return <p>此内容不属于题库。</p>;
  const back = collectionBack(
    { ...loc.state, collection: loc.state?.collection || loc.state?.back },
    "/workspace/content/question",
    loc.search,
  );
  const ids: number[] = Array.isArray(loc.state?.ids) ? loc.state.ids : [];
  const index = ids.indexOf(item.id);
  const url = new URL(back.to, location.origin);
  url.searchParams.set("item", String(item.id));
  return (
    <article className="question-page">
      <div className="question-actions">
        <Link to={url.pathname + url.search} state={back.state}>
          ← 返回题库
        </Link>
        {index >= 0 && (
          <>
            {index > 0 && (
              <Link
                replace
                state={loc.state}
                to={withReturnTo(
                  "/workspace/questions/" + ids[index - 1],
                  back.to,
                )}
              >
                上一题
              </Link>
            )}
            <span>
              {loc.state.offset + index + 1} / {loc.state.total}
            </span>
            {index + 1 < ids.length && (
              <Link
                replace
                state={loc.state}
                to={withReturnTo(
                  "/workspace/questions/" + ids[index + 1],
                  back.to,
                )}
              >
                下一题
              </Link>
            )}
          </>
        )}
        <Link to={"/workspace/practice?question=" + item.id}>练习此题</Link>
        <details className="question-more">
          <summary>更多操作</summary>
          <div className="question-more-actions">
            <Link
              to={withReturnTo(
                "/workspace/editor/" + id,
                url.pathname + url.search,
              )}
              state={{
                collection: url.pathname + url.search,
                collectionKey: loc.state?.collectionKey,
              }}
            >
              编辑题目
            </Link>
            {!focus && (
              <Button variant="ghost" onClick={() => setFocus(true)}>
                进入全屏
              </Button>
            )}
            <Button
              variant="ghost"
              onClick={async () => {
                try {
                  await patch("/content/" + id + "/personal", {
                    favorite: !item.favorite,
                  });
                  await refresh("question", "content", "candidate-audit");
                } catch (e) {
                  errorToast(e);
                }
              }}
            >
              {item.favorite ? "★ 已收藏" : "☆ 收藏"}
            </Button>
            <Button
              variant="ghost"
              onClick={() =>
                void download("/v3/questions/" + id + "/export").catch(
                  errorToast,
                )
              }
            >
              导出 Markdown
            </Button>
            <ExistingFormat key={"format-" + item.id} qid={item.id} />
          </div>
        </details>
      </div>
      <QuestionReader key={id} item={item} titleAs="h1" />
    </article>
  );
}
