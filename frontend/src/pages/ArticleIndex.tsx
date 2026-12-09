import { Link, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { PageHead, Loading, ErrorState } from "../components/ui";
import { useCollectionScroll, withReturnTo } from "../lib/collectionRoute";
type Row = {
  id: number;
  title: string;
  tags: string[];
  category: string | null;
  created_at: string;
};
export default function ArticleIndex({ by }: { by: "分类" | "标签" | "归档" }) {
  const location = useLocation();
  const q = useQuery({
    queryKey: ["article-index"],
    queryFn: () => api<Row[]>("/public/articles/index"),
  });
  const remember = useCollectionScroll(!!q.data && !q.isFetching);
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const groups = new Map<string, Row[]>();
  for (const row of q.data) {
    const keys =
      by === "分类"
        ? [row.category || "未分类"]
        : by === "标签"
          ? row.tags
          : [row.created_at.slice(0, 7)];
    for (const key of keys) groups.set(key, [...(groups.get(key) || []), row]);
  }
  return (
    <div className="public-container">
      <PageHead title={"文章" + by} />
      <div className="v3-controls">
        <Link to="/blog">全部文章</Link>
        <Link to="/categories">分类</Link>
        <Link to="/tags">标签</Link>
        <Link to="/archive">按月归档</Link>
      </div>
      {!groups.size && <p>暂无公开内容</p>}
      {Array.from(groups, ([key, rows]) => (
        <section key={key} style={{ marginBlock: 32 }}>
          <h2>
            {key} <small>({rows.length})</small>
          </h2>
          {rows.map((row) => (
            <div className="v3-file" key={row.id}>
              <Link
                to={withReturnTo(
                  "/blog/" + row.id,
                  location.pathname + location.search,
                )}
                state={{ collectionKey: location.key }}
                onClick={remember}
              >
                {row.title}
              </Link>
              <small>{row.created_at.slice(0, 10)}</small>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
