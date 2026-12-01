import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, params } from "../lib/api";
import type { components } from "../lib/content-contract";
import { useDebounce } from "../lib/hooks";
import { kindLabels } from "../lib/types";
import { Button } from "./ui";
import "./KnowledgeLinks.css";

type Reference = {
  direction: "in" | "out";
  id: number;
  title: string;
  deleted: boolean;
  bound_version: number;
  changed: boolean;
};
type SearchResult = components["schemas"]["SearchResult"];

export function KnowledgeLinks({ contentId }: { contentId: number }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const term = useDebounce(query.trim());
  const key = ["knowledge-links", contentId];
  const endpoint = `/research/links/${contentId}`;
  const links = useQuery({
    queryKey: key,
    queryFn: () => api<Reference[]>(endpoint),
    enabled: open,
    staleTime: 0,
  });
  const search = useQuery({
    queryKey: ["search", "knowledge-links", term],
    queryFn: ({ signal }) =>
      api<SearchResult>("/search?" + params({ q: term, limit: 25 }), {
        signal,
      }),
    enabled: open && !!term && term === query.trim(),
  });
  const edit = useMutation({
    mutationFn: ({ id, method }: { id: number; method: "PUT" | "DELETE" }) =>
      api<Reference[]>(`${endpoint}/${id}`, { method }),
    onSuccess: (updated, action) => {
      client.setQueryData(key, updated);
      void client.invalidateQueries({
        queryKey: ["knowledge-links", action.id],
      });
      if (action.method === "PUT") setQuery("");
    },
  });

  const outbound = links.data?.filter((item) => item.direction === "out") ?? [];
  const inbound = links.data?.filter((item) => item.direction === "in") ?? [];
  const matches =
    search.data?.items.filter(
      (item) =>
        item.kind in kindLabels &&
        item.id !== contentId &&
        !outbound.some((ref) => ref.id === item.id),
    ) ?? [];

  function list(items: Reference[], direction: Reference["direction"]) {
    return (
      <div>
        <h4>{direction === "out" ? "引用的资料" : "引用本文的资料"}</h4>
        {items.length === 0 && (
          <p className="muted">
            {direction === "out" ? "尚未引用其他资料。" : "尚无反向引用。"}
          </p>
        )}
        <ul>
          {items.map((item) => (
            <li key={item.id}>
              <div>
                {item.deleted ? (
                  <span>{item.title} · 已在回收站</span>
                ) : (
                  <Link to={`/workspace/editor/${item.id}`}>{item.title}</Link>
                )}
                <small>
                  引用时 v{item.bound_version}
                  {item.changed &&
                    (direction === "out" ? " · 资料已更新" : " · 本文已更新")}
                </small>
              </div>
              {direction === "out" && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={edit.isPending}
                  aria-label={`移除引用 ${item.title}`}
                  onClick={() => edit.mutate({ id: item.id, method: "DELETE" })}
                >
                  移除
                </Button>
              )}
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <details
      className="knowledge-links"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>知识引用与反向引用</summary>
      {open && (
        <div className="knowledge-links-body">
          {links.isPending ? (
            <p role="status">读取引用中…</p>
          ) : links.isError ? (
            <p role="alert">
              读取引用失败。
              <Button
                type="button"
                size="sm"
                onClick={() => void links.refetch()}
              >
                重试
              </Button>
            </p>
          ) : (
            <>
              {list(outbound, "out")}
              {list(inbound, "in")}
              <label>
                添加资料引用
                <input
                  type="search"
                  maxLength={200}
                  value={query}
                  placeholder="输入本地资料标题或正文"
                  aria-label="搜索可引用资料"
                  onChange={(event) => setQuery(event.target.value)}
                />
              </label>
              {!!query.trim() &&
                (term !== query.trim() || search.isPending ? (
                  <p role="status">搜索中…</p>
                ) : search.isError ? (
                  <p role="alert">
                    搜索失败。
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => void search.refetch()}
                    >
                      重试
                    </Button>
                  </p>
                ) : matches.length === 0 ? (
                  <p role="status">没有可以添加的匹配资料。</p>
                ) : (
                  <ul aria-label="可引用的资料">
                    {matches.map((item) => (
                      <li key={item.id}>
                        <span>{item.title}</span>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          disabled={edit.isPending}
                          aria-label={`引用 ${item.title}`}
                          onClick={() =>
                            edit.mutate({ id: item.id, method: "PUT" })
                          }
                        >
                          引用
                        </Button>
                      </li>
                    ))}
                  </ul>
                ))}
              {edit.isError && <p role="alert">{edit.error.message}</p>}
            </>
          )}
        </div>
      )}
    </details>
  );
}
