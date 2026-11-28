import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Plus, Trash2, X, Search, Link2 } from "lucide-react";
import { api, params } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import type { Content, PageResult } from "../lib/types";
import { Button, IconButton, Loading } from "./ui";
export type Milestone = { id: string; title: string; completed: boolean };
export function normalizeMilestones(value: unknown): Milestone[] {
  if (typeof value === "string")
    return value
      .split("\n")
      .map((title) => title.trim())
      .filter(Boolean)
      .map((title, index) => ({
        id: `legacy-${index}`,
        title,
        completed: false,
      }));
  if (!Array.isArray(value)) return [];
  return value
    .filter((item) => item && typeof item.title === "string")
    .map((item, index) => ({
      id: String(item.id || `milestone-${index}`),
      title: item.title,
      completed: !!item.completed,
    }));
}
export function MilestoneEditor({
  value,
  onChange,
}: {
  value: unknown;
  onChange: (value: Milestone[]) => void;
}) {
  const milestones = normalizeMilestones(value);
  return (
    <fieldset className="milestone-editor">
      <legend>阶段里程碑</legend>
      <p className="field-hint">
        没有关联任务时，完成里程碑会直接更新计划进度。
      </p>
      {milestones.map((item, index) => (
        <div className="milestone-edit-row" key={item.id}>
          <input
            type="checkbox"
            aria-label={`完成里程碑 ${index + 1}`}
            checked={item.completed}
            onChange={(event) =>
              onChange(
                milestones.map((m) =>
                  m.id === item.id
                    ? { ...m, completed: event.target.checked }
                    : m,
                ),
              )
            }
          />
          <input
            aria-label={`里程碑 ${index + 1} 标题`}
            value={item.title}
            placeholder="一个可以确认完成的阶段成果"
            onChange={(event) =>
              onChange(
                milestones.map((m) =>
                  m.id === item.id ? { ...m, title: event.target.value } : m,
                ),
              )
            }
          />
          <IconButton
            label={`删除里程碑 ${index + 1}`}
            onClick={() => onChange(milestones.filter((m) => m.id !== item.id))}
          >
            <Trash2 size={15} />
          </IconButton>
        </div>
      ))}
      <Button
        variant="secondary"
        size="sm"
        onClick={() =>
          onChange([
            ...milestones,
            { id: crypto.randomUUID(), title: "", completed: false },
          ])
        }
      >
        <Plus size={14} />
        添加里程碑
      </Button>
    </fieldset>
  );
}
export function RelatedContentPicker({
  kind,
  ids,
  onChange,
}: {
  kind: "question" | "note";
  ids: number[];
  onChange: (ids: number[]) => void;
}) {
  const [search, setSearch] = useState("");
  const query = useDebounce(search);
  const label = kind === "question" ? "题目" : "笔记";
  const result = useQuery<PageResult<Content>>({
    queryKey: ["plan-content-options", kind, query],
    queryFn: () => api(`/content?${params({ kind, q: query, page_size: 20 })}`),
  });
  const selected = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["related-content", id],
      queryFn: () => api<Content>(`/content/${id}`),
      retry: false,
    })),
  });
  return (
    <fieldset className="related-content-picker">
      <legend>关联{label}</legend>
      <div className="selected-related">
        {ids.map((id, index) => (
          <span key={id}>
            <Link to={`/workspace/editor/${id}`}>
              {selected[index]?.data?.title || `${label} #${id}`}
            </Link>
            <IconButton
              label={`取消关联${selected[index]?.data?.title || `${label} ${id}`}`}
              onClick={() => onChange(ids.filter((current) => current !== id))}
            >
              <X size={13} />
            </IconButton>
          </span>
        ))}
      </div>
      <div className="search-field">
        <Search size={15} />
        <input
          aria-label={`搜索可关联${label}`}
          value={search}
          placeholder={`搜索${label}标题或正文`}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      <div className="related-picker-results">
        {result.isLoading ? (
          <Loading />
        ) : result.isError ? (
          <p className="muted">暂时无法读取{label}，请稍后重试。</p>
        ) : result.data?.items?.length ? (
          result.data.items.map((item) => (
            <label key={item.id}>
              <input
                type="checkbox"
                checked={ids.includes(item.id)}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...ids, item.id]
                      : ids.filter((id) => id !== item.id),
                  )
                }
              />
              <span>{item.title}</span>
              <small>#{item.id}</small>
            </label>
          ))
        ) : (
          <p className="muted">没有匹配的{label}</p>
        )}
      </div>
      <p className="field-hint">显示前 20 条结果，可输入关键词继续查找。</p>
    </fieldset>
  );
}
export function RelatedContentLinks({ ids }: { ids: number[] }) {
  const [expanded, setExpanded] = useState(false);
  const queries = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["related-content", id],
      queryFn: () => api<Content>(`/content/${id}`),
      enabled: expanded,
      retry: false,
    })),
  });
  if (!ids.length) return null;
  return (
    <div className="plan-related-links">
      <button
        type="button"
        className="text-link"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <Link2 size={14} />
        关联知识 · {ids.length}
      </button>
      {expanded && (
        <ul>
          {ids.map((id, index) => (
            <li key={id}>
              <Link to={`/workspace/editor/${id}`}>
                {queries[index]?.data?.title || `知识 #${id}`}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
