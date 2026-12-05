import { useEffect, useId, useRef, useState } from "react";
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
  type LucideIcon,
} from "lucide-react";
import { Modal } from "./ui";
import { useUI } from "../lib/store";
import { api, params } from "../lib/api";
import { useAuth, useDebounce } from "../lib/hooks";
import { kindLabels, publicPaths, type Kind } from "../lib/types";

import type { SearchResult } from "../lib/contentApi";
import { workspaceDestinations } from "../lib/workspaceNavigation";
import { privateSearchKey } from "../lib/privateDrafts";
type SearchItem = {
  id?: number;
  kind?: string;
  title?: string;
  name?: string;
  excerpt?: string;
  snippet?: string;
  url?: string;
  path?: string;
  query?: string;
  icon?: LucideIcon;
};
type CommandAction = SearchItem & {
  title: string;
  url: string;
  keywords: string;
};
type ResultGroup = { id: string; label: string; items: SearchItem[] };

const managementActions: CommandAction[] = [
  {
    title: "工作台概览",
    url: "/workspace",
    icon: LayoutDashboard,
    keywords: "首页 dashboard overview workspace",
  },
  { title: "新建题目", url: "/workspace/new/question", icon: Plus, keywords: "创建 question" },
  {
    title: "新建技术笔记",
    url: "/workspace/new/note",
    icon: Plus,
    keywords: "创建 编辑 文档 markdown note new",
  },
  {
    title: "历史研究归档",
    url: "/workspace/research",
    icon: Search,
    keywords: "证据 来源 报告 research evidence",
  },
  {
    title: "导入 PDF 与图片",
    url: "/workspace/import",
    icon: Upload,
    keywords: "上传 扫描 识别 文档 ocr import upload image",
  },
  {
    title: "网站与公开设置",
    url: "/workspace/settings",
    icon: Settings,
    keywords: "管理 主题 外观 权限 隐私 settings admin privacy theme",
  },
];
const publicActions: CommandAction[] = [
  { title: "个人主页", url: "/", icon: LayoutDashboard, keywords: "首页 home" },
  {
    title: "博客文章",
    url: "/blog",
    icon: FileText,
    keywords: "文章 blog article",
  },
  {
    title: "进入学习工作台",
    url: "/login",
    icon: LayoutDashboard,
    keywords: "登录 login workspace",
  },
];
const resultLabels: Record<string, string> = {
  ...kindLabels,
  category: "知识分类",
  tag: "标签",
  task: "学习任务",
};

function destination(item: SearchItem, privateMode: boolean) {
  const kind = item.kind as Kind;
  const url =
    item.url ||
    item.path ||
    (item.id !== undefined
      ? privateMode
        ? `/workspace/editor/${item.id}`
        : publicPaths[kind]
          ? `/${publicPaths[kind]}/${item.id}`
          : ""
      : "");
  if (
    !/^\/(?!\/)/.test(url) ||
    Array.from(url).some((char) => char === "\\" || char.charCodeAt(0) < 32)
  )
    return undefined;
  if (!privateMode && /^\/workspace(?:\/|$)/.test(url)) return undefined;
  return url;
}

function readRecent(key: string, privateMode: boolean): SearchItem[] {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(key) || "[]");
    if (!Array.isArray(stored)) return [];
    return stored
      .flatMap((item): SearchItem[] => {
        if (!item || typeof item !== "object" || typeof item.title !== "string")
          return [];
        if (typeof item.query === "string" && item.query.trim())
          return [{ title: item.title, query: item.query }];
        if (typeof item.url === "string" && destination(item, privateMode))
          return [
            {
              title: item.title,
              url: item.url,
              kind: typeof item.kind === "string" ? item.kind : undefined,
            },
          ];
        return [];
      })
      .slice(0, 8);
  } catch {
    return [];
  }
}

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
  const auth = useAuth();
  const listId = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate(),
    loc = useLocation(),
    workspaceRoute = /^\/workspace(?:\/|$)/.test(loc.pathname),
    privateMode = workspaceRoute && Boolean(auth.data),
    query = q.trim(),
    debounced = useDebounce(q);
  const { data, isFetching, isError } = useQuery<SearchResult>({
    queryKey: ["search", privateMode, debounced],
    queryFn: () =>
      api(
        `${privateMode ? "/search" : "/public/search"}?${params({ q: debounced })}`,
      ),
    enabled:
      command &&
      debounced.trim().length > 0 &&
      (!workspaceRoute || privateMode || (!auth.isError && !auth.isLoading)),
  });
  const words = query
    .normalize("NFKC")
    .toLocaleLowerCase()
    .split(/\s+/)
    .filter(Boolean);
  const actions = (privateMode ? managementActions : publicActions).filter(
    (action) => {
      const searchable = `${action.title} ${action.keywords}`
        .normalize("NFKC")
        .toLocaleLowerCase();
      return words.every((word) => searchable.includes(word));
    },
  );
  const recentKey = privateMode
    ? privateSearchKey()
    : "margin-search-public";
  const recent = readRecent(recentKey, privateMode);
  const groups: ResultGroup[] = [];
  if (!query && recent.length)
    groups.push({
      id: "recent",
      label: "最近搜索与访问",
      items: recent
        .slice(0, 5)
        .map((item) => ({ ...item, icon: item.query ? Search : FileText })),
    });
  if (actions.length)
    groups.push({
      id: "actions",
      label: privateMode ? "管理操作" : "快捷导航",
      items: actions,
    });
  // Never expose a previous query's results during debounce, and never mix
  // public and private query caches. Keep the first matching type's relevance.
  if (query && query === debounced.trim() && !isError) {
    const byKind = new Map<string, SearchItem[]>();
    for (const item of data?.items || []) {
      if (!destination(item, privateMode)) continue;
      const kind = item.kind || "other";
      if (!byKind.has(kind)) byKind.set(kind, []);
      byKind.get(kind)!.push(item);
    }
    for (const [kind, items] of byKind)
      groups.push({
        id: `content-${kind}`,
        label: resultLabels[kind] || "其他内容",
        items,
      });
  }
  if (privateMode && query) {
    const routes = workspaceDestinations.filter(route =>
      !actions.some(action => action.url === route.to) &&
      words.every(word => `${route.label} ${route.keywords || ""}`.toLocaleLowerCase().includes(word))
    );
    if (routes.length) groups.push({ id: "routes", label: "工作台导航", items: routes.map(route => ({
      title: route.label, url: route.to, icon: route.icon,
    })) });
  }
  let position = 0;
  const indexedGroups = groups.map((group) => ({
    ...group,
    items: group.items.map((item) => ({ item, index: position++ })),
  }));
  const results = indexedGroups.flatMap((group) =>
    group.items.map(({ item }) => item),
  );
  const searching =
    Boolean(query) && (query !== debounced.trim() || isFetching);

  function open(item: SearchItem) {
    if (item.query) {
      setQ(item.query);
      return;
    }
    const url = destination(item, privateMode);
    if (!url) return;
    const entries = [
      ...(query ? [{ title: query, query }] : []),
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
    try {
      sessionStorage.setItem(recentKey, JSON.stringify(entries));
    } catch {
      // Optional history must not prevent opening a real result.
    }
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
  useEffect(() => setActive(0), [q, data, privateMode, command]);
  useEffect(() => {
    if (command)
      listRef.current
        ?.querySelector<HTMLButtonElement>(`[data-command-index="${active}"]`)
        ?.scrollIntoView({ block: "nearest" });
  }, [active, command, results.length]);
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
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={command}
          aria-controls={listId}
          aria-activedescendant={
            results[active] ? `${listId}-option-${active}` : undefined
          }
          autoFocus
          autoComplete="off"
          maxLength={200}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索笔记、题目、项目…"
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActive((a) =>
                Math.max(0, Math.min(a + 1, results.length - 1)),
              );
            }
            if (e.key === "ArrowUp") {
              e.preventDefault();
              setActive((a) => Math.max(a - 1, 0));
            }
            if (e.key === "Enter" && results[active]) {
              e.preventDefault();
              open(results[active]);
            }
          }}
        />
      </div>
      <div
        ref={listRef}
        id={listId}
        className="command-results"
        role="listbox"
        aria-label="搜索结果"
        aria-busy={searching}
      >
        {searching && (
          <p className="muted command-hint" role="status">
            正在搜索内容…
          </p>
        )}
        {isError && query && (
          <p className="muted command-hint" role="status">
            内容搜索暂时不可用，请稍后重试。
          </p>
        )}
        {!searching && !isError && results.length === 0 && (
          <p className="muted command-hint">
            没有找到相关内容，试试其他关键词。
          </p>
        )}
        {indexedGroups.map((group) => (
          <div
            key={group.id}
            role="group"
            aria-labelledby={`${listId}-${group.id}`}
            className="command-results"
            style={{ padding: 0, maxHeight: "none", overflow: "visible" }}
          >
            <h3
              id={`${listId}-${group.id}`}
              style={{
                margin: 0,
                padding: "12px 12px 5px",
                fontSize: 12,
                fontFamily: "inherit",
                fontWeight: 600,
                color: "var(--text-muted)",
              }}
            >
              {group.label}
              <span aria-hidden="true"> · {group.items.length}</span>
            </h3>
            {group.items.map(({ item, index: i }) => {
              const Icon = item.icon || FileText;
              const title = item.title || item.name || "未命名内容";
              return (
                <button
                  key={`${group.id}-${item.kind}-${item.id ?? item.url ?? item.query ?? i}`}
                  id={`${listId}-option-${i}`}
                  data-command-index={i}
                  type="button"
                  role="option"
                  aria-label={
                    item.kind
                      ? `${title} · ${resultLabels[item.kind] || "内容"}`
                      : title
                  }
                  tabIndex={-1}
                  aria-selected={active === i}
                  className={active === i ? "selected" : ""}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => open(item)}
                >
                  <Icon size={18} />
                  <span>
                    <strong>
                      <Highlight text={title} query={query} />
                    </strong>
                    {(item.excerpt || item.snippet) && (
                      <small>
                        <Highlight
                          text={(item.excerpt || item.snippet || "").replace(
                            /<[^>]*>/g,
                            "",
                          )}
                          query={query}
                        />
                      </small>
                    )}
                  </span>
                  {item.kind && (
                    <small>{resultLabels[item.kind] || "内容"}</small>
                  )}
                  <CornerDownLeft size={14} />
                </button>
              );
            })}
          </div>
        ))}
      </div>
      <div className="command-footer">
        <span>↑ ↓ 选择</span>
        <span>Enter 打开</span>
        <span>Esc 关闭</span>
      </div>
    </Modal>
  );
}
