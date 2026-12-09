import { useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { api, params } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import type { Content, PageResult } from "../lib/types";
import { Button, ErrorState } from "./ui";

export function RelatedQuestionPicker({
  ids,
  onChange,
  disabled = false,
}: {
  ids: number[];
  onChange: (ids: number[]) => void;
  disabled?: boolean;
}) {
  const selected = [
    ...new Set(ids.filter((id) => Number.isSafeInteger(id) && id > 0)),
  ];
  const [search, setSearch] = useState("");
  const term = useDebounce(search.trim());
  const records = useQueries({
    queries: selected.map((id) => ({
      queryKey: ["related-content", id],
      queryFn: () => api<Content>(`/content/${id}`),
      retry: false,
    })),
  });
  const results = useQuery({
    queryKey: ["link-candidates", "interview-questions", term],
    queryFn: ({ signal }) =>
      api<PageResult<Content>>(
        "/content?" + params({ kind: "question", q: term, page_size: 20 }),
        { signal },
      ),
    enabled: !!term,
  });
  const ready = !!term && term === search.trim();
  return (
    <section
      className="related-question-picker"
      aria-label="本次面试涉及的题目"
    >
      <h3>本次面试涉及的题目</h3>
      <p className="muted">
        选择已有题目建立关联。实际回答与薄弱点记录在本次面试中，参考答案保持独立。
      </p>
      <label>
        搜索已有题目
        <input
          value={search}
          maxLength={200}
          disabled={disabled}
          placeholder="按标题、标签或知识点搜索"
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {search.trim() && (!ready || results.isFetching) && (
        <p role="status">正在查找题目…</p>
      )}
      {ready && results.isError && (
        <ErrorState
          error={results.error}
          retry={() => void results.refetch()}
        />
      )}
      {ready && !results.isFetching && results.isSuccess && (
        <ul className="question-picker-results">
          {results.data.items
            .filter((item) => !selected.includes(item.id))
            .map((item) => (
              <li key={item.id}>
                <div>
                  <strong>{item.title}</strong>
                  <small>{item.tags?.join(" · ")}</small>
                </div>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={disabled}
                  aria-label={`关联题目 ${item.title}`}
                  onClick={() => {
                    onChange([...selected, item.id]);
                    setSearch("");
                  }}
                >
                  关联
                </Button>
              </li>
            ))}
          {!results.data.items.some((item) => !selected.includes(item.id)) && (
            <li className="muted">没有尚未关联的匹配题目。</li>
          )}
        </ul>
      )}
      <ul className="question-picker-selected" aria-label="已关联题目">
        {selected.map((id, index) => (
          <li key={id}>
            <span>
              {records[index].data?.title || `题目 #${id}`}
              {records[index].data?.deleted_at
                ? " · 已在回收站"
                : records[index].isError
                  ? " · 暂无法读取"
                  : ""}
            </span>
            <Button
              size="sm"
              variant="ghost"
              disabled={disabled}
              aria-label={`移除题目关联 ${records[index].data?.title || id}`}
              onClick={() => onChange(selected.filter((value) => value !== id))}
            >
              移除关联
            </Button>
          </li>
        ))}
        {!selected.length && (
          <li className="muted">
            尚未关联题目。新遇到的问题可以通过“转为题库”单独创建。
          </li>
        )}
      </ul>
    </section>
  );
}
