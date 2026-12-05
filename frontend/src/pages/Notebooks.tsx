import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, put, post, patch, refresh, download } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, Loading, ErrorState, PageHead, Modal } from "../components/ui";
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
  const [params, set] = useSearchParams(),
    go = useNavigate(),
    [search, find] = useState("");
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
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Loading />;
  const { folders, notes } = q.data,
    folder = folders.find((f) => f.id === Number(params.get("folder"))),
    parent = folder?.id ?? null;
  const show = (id: number | null) => {
    find("");
    set(id ? { folder: String(id) } : {});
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
          go("/workspace/editor/" + r.id, {
            state: { collection: location.pathname + location.search },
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
      params.has("recent")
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
    void run(() =>
      put(base + "/order", { folders: isFolder, parent_id: parent, ids }),
    );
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
  if (params.has("recent"))
    visible.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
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
      <div className="v3-controls">
        <Button variant="ghost" onClick={() => go("/workspace/notebooks")}>
          根目录
        </Button>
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
      </div>
      <input
        placeholder="搜索文档标题"
        aria-label="搜索文档标题"
        value={search}
        onChange={(e) => find(e.target.value)}
      />
      {!saved &&
        !search &&
        !params.has("recent") &&
        folders
          .filter((f) => f.parent_id === parent)
          .map((f) => (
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
              <Button variant="ghost" onClick={() => show(f.id)}>
                ▸ {f.name}
              </Button>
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
                    void run(() => post(base + "/folders/" + f.id + "/trash"));
                }}
              >
                移入回收站
              </Button>
              {picker("f" + f.id, parent)}
            </div>
          ))}
      {visible.map((n) => (
        <div
          className="v3-file"
          key={n.id}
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
            state={{ collection: location.pathname + location.search }}
            to={"/workspace/editor/" + n.id}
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
          {picker("n" + n.id, n.folder_id)}
        </div>
      ))}
      {!visible.length && <p className="muted">这里暂无文档。</p>}
    </>
  );
}
