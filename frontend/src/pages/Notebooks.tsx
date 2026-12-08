import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, put, post, patch, refresh, download } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, Loading, ErrorState, PageHead, Modal } from "../components/ui";
import {
  parseCollectionRoute,
  useCollectionParams,
  useCollectionScroll,
  withReturnTo,
} from "../lib/collectionRoute";
type Folder = {
  id: number;
  parent_id: number | null;
  name: string;
  position: number;
};
type Doc = {
  id: number;
  folder_id: number | null;
  title: string;
  favorite: boolean;
  updated_at: string;
  position: number | null;
};
const base = "/v3/notebooks";
export default function Notebooks({ saved = false }: { saved?: boolean }) {
  const [params, update] = useCollectionParams(),
    go = useNavigate(),
    loc = useLocation();
  const search = (params.get("q") || "").slice(0, 200);
  const sort = ["title", "updated_at"].includes(params.get("sort") || "")
    ? params.get("sort")!
    : "position";
  const [dialog, open] = useState<"note" | "folder" | Folder | null>(null),
    [name, rename] = useState(""),
    [busy, setBusy] = useState(false);
  const q = useQuery({
    queryKey: ["notebooks"],
    queryFn: () =>
      api<{
        folders: Folder[];
        notes: Doc[];
        trash: { id: number; name: string }[];
      }>(base),
    refetchOnMount: "always",
  });
  const remember = useCollectionScroll(!!q.data && !q.isFetching);
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const { folders, notes } = q.data,
    folder = folders.find((f) => f.id === Number(params.get("folder"))),
    parent = folder?.id ?? null;
  const change = (key: string, value: string) => {
    update(
      (next) => {
        if (value) next.set(key, value);
        else next.delete(key);
        next.delete("item");
        if (key !== "page") next.delete("page");
      },
      { replace: key !== "page", preventScrollReset: key !== "page" },
    );
  };
  const show = (id: number | null) => {
    update((next) => {
      for (const key of ["q", "recent", "item", "page"]) next.delete(key);
      if (id) next.set("folder", String(id));
      else next.delete("folder");
    });
  };
  const returnFor = (id: number) => {
    const next = new URLSearchParams(params);
    next.set("item", String(id));
    return loc.pathname + "?" + next.toString();
  };
  async function run(fn: () => Promise<unknown>) {
    try {
      await fn();
      await refresh(
        "notebooks",
        "overview",
        "content",
        "content-detail",
        "search",
        "public-content",
        "home-content",
      );
    } catch (e) {
      errorToast(e);
    }
  }
  async function submit() {
    if (!dialog || busy || !name.trim()) return;
    setBusy(true);
    await run(async () => {
      const data = { name: name.trim(), parent_id: parent };
      if (typeof dialog === "object")
        await put(base + "/folders/" + dialog.id, {
          ...data,
          position: dialog.position,
        });
      else {
        const r = await post<{ id: number }>(
          base + (dialog === "note" ? "/notes" : "/folders"),
          data,
        );
        if (dialog === "note")
          go(withReturnTo("/workspace/editor/" + r.id, returnFor(r.id)), {
            state: { ...remember(), collection: returnFor(r.id) },
          });
        else show(r.id);
      }
      open(null);
    });
    setBusy(false);
  }
  function move(key: string, to: number | null) {
    const f = folders.find((f) => "f" + f.id === key),
      n = notes.find((n) => "n" + n.id === key);
    if (f || n)
      void run(() =>
        put(base + (f ? "/folders/" + f.id : "/notes/" + n?.id), {
          ...(f ? { name: f.name } : {}),
          parent_id: to,
        }),
      );
  }
  function reorder(source: string, target: string) {
    if (
      source[0] !== target[0] ||
      source === target ||
      saved ||
      search ||
      params.has("recent") ||
      sort !== "position"
    )
      return;
    const isFolder = source[0] === "f",
      ids = (
        isFolder ? folders.filter((f) => f.parent_id === parent) : visible
      ).map((r) => r.id);
    const from = ids.indexOf(Number(source.slice(1))),
      to = ids.indexOf(Number(target.slice(1)));
    if (from < 0 || to < 0) return;
    ids.splice(to, 0, ...ids.splice(from, 1));
    void run(async () => {
      await put(base + "/order", { folders: isFolder, parent_id: parent, ids });
      toast(`已移至当前目录第 ${to + 1} 位`);
    });
  }
  const canReorder =
    !saved && !search && !params.has("recent") && sort === "position";
  function orderButtons(key: string, ids: number[]) {
    const index = ids.indexOf(Number(key.slice(1)));
    return canReorder ? (
      <div
        className="notebook-order-actions"
        role="group"
        aria-label="调整顺序"
      >
        <Button
          variant="ghost"
          size="sm"
          disabled={index <= 0}
          onClick={() => reorder(key, key[0] + ids[index - 1])}
        >
          上移
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={index < 0 || index >= ids.length - 1}
          onClick={() => reorder(key, key[0] + ids[index + 1])}
        >
          下移
        </Button>
      </div>
    ) : null;
  }
  function picker(key: string, current: number | null) {
    return (
      <select
        aria-label="移动到文件夹"
        value={current || 0}
        onChange={(e) => move(key, Number(e.target.value) || null)}
      >
        <option value={0}>根目录</option>
        {folders
          .filter((f) => "f" + f.id !== key)
          .map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
      </select>
    );
  }
  const visible = notes
    .filter((n) =>
      saved
        ? n.favorite
        : search || params.has("recent") || n.folder_id === parent,
    )
    .filter((n) => n.title.toLowerCase().includes(search.toLowerCase()));
  if (params.has("recent") || sort === "updated_at")
    visible.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  else if (sort === "title")
    visible.sort((a, b) => a.title.localeCompare(b.title, "zh-CN"));
  const pageSize = 50;
  const pageCount = Math.max(1, Math.ceil(visible.length / pageSize));
  const currentPage = Math.min(parseCollectionRoute(params).page, pageCount);
  const displayed = visible.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize,
  );
  const noteIds = visible.map((note) => note.id);
  const childFolders = folders.filter((f) => f.parent_id === parent);
  const folderIds = childFolders.map((child) => child.id);
  const ancestors: Folder[] = [];
  let ancestor = folder;
  const seen = new Set<number>();
  while (ancestor && !seen.has(ancestor.id)) {
    seen.add(ancestor.id);
    ancestors.unshift(ancestor);
    ancestor = folders.find((f) => f.id === ancestor?.parent_id);
  }
  return (
    <>
      <Modal
        title={
          dialog === "note"
            ? "新建文档"
            : dialog === "folder"
              ? "新建文件夹"
              : "重命名"
        }
        open={!!dialog}
        onOpenChange={(v) => {
          if (!v && !busy) open(null);
        }}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <label>
            名称
            <input
              autoFocus
              maxLength={120}
              value={name}
              onChange={(e) => rename(e.target.value)}
            />
          </label>
          <Button type="submit" disabled={!name.trim()} busy={busy}>
            确定
          </Button>
        </form>
      </Modal>
      <PageHead
        title={
          saved
            ? "收藏笔记"
            : params.has("recent")
              ? "最近编辑"
              : folder?.name || "我的文档"
        }
        actions={
          !saved && (
            <>
              <Button
                onClick={() => {
                  rename("");
                  open("note");
                }}
              >
                新建文档
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  rename("");
                  open("folder");
                }}
              >
                新建文件夹
              </Button>
            </>
          )
        }
      />
      <nav
        className="v3-controls notebook-breadcrumbs"
        aria-label="文档目录路径"
      >
        <Button variant="ghost" onClick={() => show(null)}>
          根目录
        </Button>
        {ancestors.map((f) => (
          <Button
            key={f.id}
            variant="ghost"
            onClick={() => show(f.id)}
            aria-current={f.id === parent ? "location" : undefined}
          >
            {f.name}
          </Button>
        ))}
        {folder && (
          <Button variant="ghost" onClick={() => show(folder.parent_id)}>
            上一级
          </Button>
        )}
        <Link to="/workspace/notebooks?recent=1">最近编辑</Link>
        <details>
          <summary>导入、导出与回收站</summary>
          {q.data.trash.map((f) => (
            <p key={f.id}>
              {f.name}{" "}
              <Button
                variant="ghost"
                onClick={() =>
                  run(() => post(base + "/folders/" + f.id + "/restore"))
                }
              >
                恢复目录为私有
              </Button>
            </p>
          ))}
          <Button
            variant="ghost"
            onClick={() =>
              download(
                base + "/archive" + (parent ? "?folder=" + parent : ""),
                "notes.zip",
              ).catch(errorToast)
            }
          >
            导出目录 ZIP
          </Button>
          <label>
            导入 Markdown 目录 ZIP
            <input
              type="file"
              accept=".zip"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const form = new FormData();
                form.append("file", file);
                e.target.value = "";
                void run(async () => {
                  const result = await api<{ count: number }>(
                    base + "/archive" + (parent ? "?folder=" + parent : ""),
                    { method: "POST", body: form },
                  );
                  toast("已导入 " + result.count + " 篇笔记");
                });
              }}
            />
          </label>
          <Link to="/workspace/content/note">批量管理</Link> ·{" "}
          <Link to="/workspace/content/note?deleted=true">笔记回收站</Link> ·{" "}
          <Link to="/workspace/content/algorithm?deleted=true">算法回收站</Link>{" "}
          ·{" "}
          <Link to="/workspace/content/interview?deleted=true">复盘回收站</Link>
        </details>
      </nav>
      <div className="notebook-toolbar">
        <input
          placeholder="搜索文档标题"
          aria-label="搜索文档标题"
          value={search}
          maxLength={200}
          onChange={(e) => change("q", e.target.value)}
        />
        <label>
          排序
          <select
            value={sort}
            onChange={(e) =>
              change(
                "sort",
                e.target.value === "position" ? "" : e.target.value,
              )
            }
          >
            <option value="position">手动顺序</option>
            <option value="updated_at">最近更新</option>
            <option value="title">标题</option>
          </select>
        </label>
        <span className="muted" role="status">
          {visible.length} 篇文档
        </span>
      </div>
      {!saved &&
        !search &&
        !params.has("recent") &&
        childFolders.map((f) => (
          <div
            className="v3-file"
            key={f.id}
            draggable
            onDragStart={(e) =>
              e.dataTransfer.setData("text/x-margin", "f" + f.id)
            }
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const key = e.dataTransfer.getData("text/x-margin");
              if (key.startsWith("f")) reorder(key, "f" + f.id);
              else move(key, f.id);
            }}
          >
            <Button
              variant="ghost"
              className="notebook-title"
              onClick={() => show(f.id)}
            >
              ▸ {f.name}
            </Button>
            <details className="file-actions">
              <summary aria-label={`操作文件夹 ${f.name}`}>更多操作</summary>
              <div className="file-actions-content">
                <Button
                  variant="ghost"
                  onClick={() => {
                    rename(f.name);
                    open(f);
                  }}
                >
                  重命名
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => {
                    if (
                      confirm(
                        "将「" +
                          f.name +
                          "」及其子目录和文档移入回收站？已公开的原文将下线，独立博客快照不受影响。恢复后文档默认为私有。",
                      )
                    )
                      void run(() =>
                        post(base + "/folders/" + f.id + "/trash"),
                      );
                  }}
                >
                  移入回收站
                </Button>
                {orderButtons("f" + f.id, folderIds)}
                {picker("f" + f.id, parent)}
              </div>
            </details>
          </div>
        ))}
      {displayed.map((n) => (
        <div
          className={
            "v3-file" +
            (params.get("item") === String(n.id) ? " is-selected" : "")
          }
          key={n.id}
          id={"notebook-item-" + n.id}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            reorder(e.dataTransfer.getData("text/x-margin"), "n" + n.id);
          }}
          draggable
          onDragStart={(e) =>
            e.dataTransfer.setData("text/x-margin", "n" + n.id)
          }
        >
          <Link
            className="notebook-title"
            aria-current={
              params.get("item") === String(n.id) ? "true" : undefined
            }
            state={{ collection: returnFor(n.id), collectionKey: loc.key }}
            onClick={remember}
            to={withReturnTo("/workspace/editor/" + n.id, returnFor(n.id))}
          >
            {n.title}
          </Link>
          <Button
            variant="ghost"
            aria-pressed={!!n.favorite}
            onClick={() =>
              run(() =>
                patch("/content/" + n.id + "/personal", {
                  favorite: !n.favorite,
                }),
              )
            }
          >
            {n.favorite ? "★ 已收藏" : "☆ 收藏"}
          </Button>
          <details className="file-actions">
            <summary aria-label={`操作文档 ${n.title}`}>更多操作</summary>
            <div className="file-actions-content">
              {orderButtons("n" + n.id, noteIds)}
              {picker("n" + n.id, n.folder_id)}
            </div>
          </details>
        </div>
      ))}
      {!visible.length && (
        <p className="muted">
          {search ? "没有匹配的文档，请调整搜索词。" : "这里暂无文档。"}
        </p>
      )}
      {pageCount > 1 && (
        <nav className="pagination" aria-label="文档分页">
          <Button
            variant="ghost"
            disabled={currentPage === 1}
            onClick={() =>
              change("page", currentPage === 2 ? "" : String(currentPage - 1))
            }
          >
            上一页
          </Button>
          <span>
            第 {currentPage} / {pageCount} 页 · 每页 {pageSize} 篇
          </span>
          <Button
            variant="ghost"
            disabled={currentPage === pageCount}
            onClick={() => change("page", String(currentPage + 1))}
          >
            下一页
          </Button>
        </nav>
      )}
    </>
  );
}
