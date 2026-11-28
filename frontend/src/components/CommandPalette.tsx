import { useEffect, useState } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Search,
  FileText,
  LayoutDashboard,
  Plus,
  Upload,
  Settings,
  CornerDownLeft,
} from "lucide-react";
import { Modal } from "./ui";
import { useUI } from "../lib/store";
import { api, params } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import { kindLabels, publicPaths, type Kind } from "../lib/types";
export function Highlight({ text, query }: { text: string; query: string }) {
  if (!query) return <>{text}</>;
  const index = text.toLocaleLowerCase().indexOf(query.toLocaleLowerCase());
  if (index < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, index)}
      <mark>{text.slice(index, index + query.length)}</mark>
      {text.slice(index + query.length)}
    </>
  );
}
export function CommandPalette() {
  const { command, setCommand } = useUI(),
    [q, setQ] = useState(""),
    [active, setActive] = useState(0),
    [, setRecentVersion] = useState(0);
  const navigate = useNavigate(),
    loc = useLocation(),
    privateMode = loc.pathname.startsWith("/workspace"),
    debounced = useDebounce(q);
  const { data, isFetching } = useQuery({
    queryKey: ["search", privateMode, debounced],
    queryFn: () =>
      api(
        `${privateMode ? "/search" : "/public/search"}?${params({ q: debounced })}`,
      ),
    enabled: command && debounced.trim().length > 0,
  });
  const actions = privateMode
    ? [
        { title: "工作台概览", url: "/workspace", icon: LayoutDashboard },
        { title: "新建技术笔记", url: "/workspace/new/note", icon: Plus },
        { title: "导入 PDF 与图片", url: "/workspace/import", icon: Upload },
        { title: "网站与公开设置", url: "/workspace/settings", icon: Settings },
      ]
    : [
        { title: "个人主页", url: "/", icon: LayoutDashboard },
        { title: "博客文章", url: "/blog", icon: FileText },
        { title: "进入学习工作台", url: "/login", icon: LayoutDashboard },
      ];
  const recentKey = privateMode
    ? "margin-search-private"
    : "margin-search-public";
  let recent: any[] = [];
  try {
    recent = JSON.parse(sessionStorage.getItem(recentKey) || "[]");
  } catch {
    /* Ignore malformed optional history. */
  }
  const results = q
    ? data?.items || []
    : [
        ...recent
          .slice(0, 5)
          .map((item) => ({ ...item, icon: item.query ? Search : FileText })),
        ...actions,
      ];
  function open(item: any) {
    if (item.query) {
      setQ(item.query);
      return;
    }
    const kind = item.kind as Kind;
    const url =
      (!privateMode && publicPaths[kind]
        ? `/${publicPaths[kind]}/${item.id}`
        : item.url || item.path) ||
      (privateMode
        ? `/workspace/editor/${item.id}`
        : `/${publicPaths[kind] || "notes"}/${item.id}`);
    const entries = [
      ...(q ? [{ title: q, query: q }] : []),
      { title: item.title || item.name, url, kind: item.kind },
      ...recent,
    ]
      .filter(
        (entry, index, array) =>
          array.findIndex(
            (x) => (x.query || x.url) === (entry.query || entry.url),
          ) === index,
      )
      .slice(0, 8);
    sessionStorage.setItem(recentKey, JSON.stringify(entries));
    setRecentVersion((v) => v + 1);
    navigate(url);
    setCommand(false);
    setQ("");
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommand(!useUI.getState().command);
      }
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [setCommand]);
  useEffect(() => setActive(0), [q, data]);
  return (
    <Modal
      open={command}
      onOpenChange={setCommand}
      title="搜索与快捷操作"
      description="搜索公开内容或当前工作台内的内容"
    >
      <div className="command-input">
        <Search size={20} />
        <input
          aria-label="全局搜索"
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索笔记、题目、项目…"
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) => Math.min(a + 1, results.length - 1));
            }
            if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => Math.max(a - 1, 0));
            }
            if (e.key === "Enter" && results[active]) open(results[active]);
          }}
        />
      </div>
      <div className="command-results" role="listbox" aria-label="搜索结果">
        {isFetching ? (
          <p className="muted command-hint">正在搜索…</p>
        ) : results.length === 0 ? (
          <p className="muted command-hint">
            没有找到相关内容，试试其他关键词。
          </p>
        ) : (
          results.map((item: any, i: number) => {
            const Icon = item.icon || FileText;
            return (
              <button
                key={`${item.kind}-${item.id || i}`}
                role="option"
                aria-selected={active === i}
                className={active === i ? "selected" : ""}
                onMouseEnter={() => setActive(i)}
                onClick={() => open(item)}
              >
                <Icon size={18} />
                <span>
                  <strong>
                    <Highlight text={item.title || item.name} query={q} />
                  </strong>
                  {(item.excerpt || item.snippet) && (
                    <small>
                      <Highlight
                        text={(item.excerpt || item.snippet).replace(
                          /<[^>]*>/g,
                          "",
                        )}
                        query={q}
                      />
                    </small>
                  )}
                </span>
                {item.kind && (
                  <small>{kindLabels[item.kind as Kind] || item.kind}</small>
                )}
                <CornerDownLeft size={14} />
              </button>
            );
          })
        )}
      </div>
      <div className="command-footer">
        <span>↑ ↓ 选择</span>
        <span>Enter 打开</span>
        <span>Esc 关闭</span>
      </div>
    </Modal>
  );
}
