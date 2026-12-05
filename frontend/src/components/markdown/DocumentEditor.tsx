import { createPortal } from "react-dom";
import { Folding, Outline } from "./Outline";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Markdown } from "@tiptap/markdown";
import Image from "@tiptap/extension-image";
import { TableKit } from "@tiptap/extension-table";
import { NodeSelection, Selection } from "@tiptap/pm/state";
import { upload } from "../../lib/api";
import { errorToast } from "../../lib/store";
import { layout, imageStyle, type ImageLayout } from "./imageLayout";
import { Button } from "../ui";

// Never give the browser a remote image URL, even while parsing pasted content.
const LocalImage = Image.extend({
  renderHTML({ HTMLAttributes: a }) {
    return [
      "img",
      {
        alt: a.alt,
        title: a.title,
        ...(/^\/api\/files\/\d+\/download$/.test(a.src) ? { src: a.src } : {}),
      },
    ];
  },
});
const extensions = [
  StarterKit.configure({ link: { openOnClick: false }, underline: false }),
  Folding,
  TableKit,
  LocalImage,
  Markdown,
];
function needsSource(value: string) {
  return (
    value.length >= 50000 ||
    /<[a-z!/]|[$]|!\[[^\]]*\]\((?!\/api\/files\/\d+\/download)/i.test(value)
  );
}
export default function DocumentEditor(
  props: Parameters<typeof RichDocument>[0],
) {
  // Keep the source editor mounted during typing, including incomplete Markdown.
  const [initialSource] = useState(() => needsSource(props.value));
  if (initialSource)
    return (
      <>
        <small>此文档使用源码编辑和实时预览，以保留原始格式。</small>
        {props.source}
      </>
    );
  return <RichDocument {...props} />;
}
function RichDocument({
  value,
  change,
  outline,
  images = {},
  setImages,
  source,
  save,
}: {
  value: string;
  change: (s: string) => void;
  outline: HTMLElement | null;
  images?: Record<string, ImageLayout>;
  setImages: (v: Record<string, ImageLayout>) => void;
  source: ReactNode;
  save: () => void;
}) {
  const [raw, setRaw] = useState(false),
    [menu, show] = useState(false),
    [blocked, block] = useState(false);
  const last = useRef<string | null>(null),
    file = useRef<HTMLInputElement>(null);
  const actions = useRef({ insert, save });
  actions.current = { insert, save };
  const editor = useEditor({
    extensions,
    content: value,
    contentType: "markdown",
    shouldRerenderOnTransaction: true,
    onUpdate: ({ editor: e }) => {
      last.current = e.getMarkdown();
      change(last.current);
    },
    editorProps: {
      attributes: { class: "markdown v3-document", "aria-label": "文档正文" },
      handleKeyDown: (_, e) => {
        if (e.isComposing) return false;
        if (
          e.key === "/" &&
          !e.metaKey &&
          !e.ctrlKey &&
          _.state.selection.$from.parentOffset === 0 &&
          _.state.selection.$from.parent.type.name === "paragraph"
        ) {
          show(true);
          return true;
        }
        if (e.key === "Escape") show(false);
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
          actions.current.save();
          return true;
        }
        return false;
      },
      handlePaste: (view, e) => {
        const f = e.clipboardData?.files[0];
        if (f) {
          void actions.current.insert(f);
          return true;
        }
        const text = e.clipboardData?.getData("text/plain");
        if (text !== undefined) view.dispatch(view.state.tr.insertText(text));
        return true;
      },
      handleDrop: (view, e, movedSlice, moved) => {
        if (moved) return false;
        const f = e.dataTransfer?.files[0];
        if (f) {
          const pos = view.posAtCoords({ left: e.clientX, top: e.clientY });
          if (pos)
            view.dispatch(
              view.state.tr.setSelection(
                Selection.near(view.state.doc.resolve(pos.pos)),
              ),
            );
          void actions.current.insert(f);
        }
        return true;
      },
    },
  });
  useLayoutEffect(() => {
    if (!editor || value === last.current) return;
    const initial = last.current === null;
    last.current = value;

    if (
      needsSource(value) ||
      /[ \t]/.test(value.slice(value.trimEnd().length))
    ) {
      block(true);
      return;
    }
    if (!initial)
      editor.commands.setContent(value, {
        contentType: "markdown",
        emitUpdate: false,
      });
    block(editor.getMarkdown() !== value);
  }, [editor, value]);
  async function insert(f: File) {
    if (!editor || !/^image\/(png|jpeg|webp)$/.test(f.type)) {
      errorToast(new Error("请选择 PNG、JPEG 或 WebP 图片"));
      return;
    }
    try {
      const a = await upload(f);
      if (!editor.isDestroyed)
        editor
          .chain()
          .focus()
          .setImage({ src: "/api/files/" + a.id + "/download", alt: "图片" })
          .run();
    } catch (e) {
      errorToast(e);
    }
  }
  function move(delta: number) {
    if (!editor) return;
    const { doc, selection, tr } = editor.state;
    const i = selection.$from.index(0),
      j = i + delta;
    if (j < 0 || j >= doc.childCount || i >= doc.childCount) return;
    const node = doc.child(i),
      from = selection.$from.posAtIndex(i, 0),
      to =
        delta < 0
          ? selection.$from.posAtIndex(j, 0)
          : selection.$from.posAtIndex(j + 1, 0) - node.nodeSize;
    tr.delete(from, from + node.nodeSize).insert(to, node);
    tr.setSelection(
      node.type.name === "image"
        ? NodeSelection.create(tr.doc, to)
        : Selection.near(tr.doc.resolve(to + 1)),
    );
    editor.view.dispatch(tr);
    editor.view.focus();
  }
  const src = editor?.getAttributes("image").src as string | undefined;
  const current = layout(src ? images[src] : undefined);
  useEffect(() => {
    if (!editor || editor.isDestroyed || raw || blocked) return;
    const root = editor.view.dom;
    for (const img of root.querySelectorAll("img")) {
      const entry = layout(images[img.getAttribute("src") || ""]);
      Object.assign(img.style, imageStyle(entry));
      img.title = entry.caption;
    }
  }, [editor, images, value, raw, blocked]);
  const locked = blocked;
  return (
    <>
      <div className="v3-controls">
        <Button variant="ghost" disabled={locked} onClick={() => setRaw(!raw)}>
          {raw ? "可视化编辑" : "Markdown 源码"}
        </Button>
        {locked && <small>为保留原始语法，当前文档使用源码编辑。</small>}
      </div>
      {raw || locked || !editor ? (
        source
      ) : (
        <>
          {outline && createPortal(<Outline editor={editor} />, outline)}
          {editor.isActive("codeBlock") && (
            <div className="v3-controls">
              <label>
                代码语言
                <input
                  maxLength={32}
                  value={editor.getAttributes("codeBlock").language || ""}
                  onChange={(e) =>
                    editor.commands.updateAttributes("codeBlock", {
                      language: e.target.value.replace(
                        /[^a-zA-Z0-9_+#.-]/g,
                        "",
                      ),
                    })
                  }
                />
              </label>
              <Button
                variant="secondary"
                onClick={() =>
                  navigator.clipboard
                    .writeText(editor.state.selection.$from.parent.textContent)
                    .catch(errorToast)
                }
              >
                复制代码
              </Button>
            </div>
          )}
          <div className="v3-toolbar">
            <button
              type="button"
              style={{ touchAction: "none" }}
              title="将当前段落或图片拖到目标段落"
              onPointerDown={(e) =>
                e.currentTarget.setPointerCapture(e.pointerId)
              }
              onPointerUp={(e) => {
                const pos = editor.view.posAtCoords({
                  left: e.clientX,
                  top: e.clientY,
                });
                if (!pos) return;
                const doc = editor.state.doc,
                  index = editor.state.selection.$from.index(0);
                const target = Math.min(
                  doc.childCount - 1,
                  doc.resolve(pos.pos).index(0),
                );
                if (target !== index) move(target - index);
              }}
            >
              ⠿ 拖动当前块
            </button>
            <select
              aria-label="移动当前块到"
              value=""
              onChange={(e) =>
                move(
                  Number(e.target.value) -
                    editor.state.selection.$from.index(0),
                )
              }
            >
              <option value="">移动到…</option>
              {Array.from({ length: editor.state.doc.childCount }, (_, i) => (
                <option key={i} value={i}>
                  {i + 1} ·{" "}
                  {editor.state.doc.child(i).textContent.slice(0, 16) ||
                    editor.state.doc.child(i).type.name}
                </option>
              ))}
            </select>
            <button type="button" onClick={() => show(!menu)}>
              ＋ 插入
            </button>
            <button
              type="button"
              onClick={() => editor.chain().focus().toggleBold().run()}
            >
              粗体
            </button>
            <button
              type="button"
              onClick={() =>
                editor.chain().focus().toggleHeading({ level: 2 }).run()
              }
            >
              标题
            </button>
            <button type="button" onClick={() => file.current?.click()}>
              图片
            </button>
            <input
              ref={file}
              hidden
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void actions.current.insert(f);
                e.target.value = "";
              }}
            />
            <button type="button" onClick={() => move(-1)}>
              上移
            </button>
            <button type="button" onClick={() => move(1)}>
              下移
            </button>
            <button
              type="button"
              onClick={() => editor.chain().focus().undo().run()}
            >
              撤销
            </button>
            <button
              type="button"
              onClick={() => editor.chain().focus().redo().run()}
            >
              重做
            </button>
            {menu && (
              <div onClick={() => show(false)}>
                <button
                  type="button"
                  onClick={() =>
                    editor.chain().focus().insertContent("/").run()
                  }
                >
                  /
                </button>
                <button
                  type="button"
                  onClick={() =>
                    editor.chain().focus().toggleBulletList().run()
                  }
                >
                  列表
                </button>
                <button
                  type="button"
                  onClick={() =>
                    editor.chain().focus().toggleBlockquote().run()
                  }
                >
                  引用
                </button>
                <button
                  type="button"
                  onClick={() => editor.chain().focus().toggleCodeBlock().run()}
                >
                  代码块
                </button>
                <button
                  type="button"
                  onClick={() =>
                    editor
                      .chain()
                      .focus()
                      .insertTable({ rows: 3, cols: 3 })
                      .run()
                  }
                >
                  表格
                </button>
              </div>
            )}
            {editor.isActive("table") && (
              <>
                <button
                  type="button"
                  onClick={() => editor.chain().focus().addRowAfter().run()}
                >
                  加行
                </button>
                <button
                  type="button"
                  onClick={() => editor.chain().focus().deleteRow().run()}
                >
                  删行
                </button>
                <button
                  type="button"
                  onClick={() => editor.chain().focus().addColumnAfter().run()}
                >
                  加列
                </button>
                <button
                  type="button"
                  onClick={() => editor.chain().focus().deleteColumn().run()}
                >
                  删列
                </button>
              </>
            )}
          </div>
          {src && (
            <div className="v3-controls">
              <label>
                图片宽度 {current.width}%
                <input
                  type="range"
                  min={20}
                  max={100}
                  value={current.width}
                  onChange={(e) =>
                    setImages({
                      ...images,
                      [src]: { ...current, width: Number(e.target.value) },
                    })
                  }
                />
              </label>
              <select
                aria-label="图片对齐"
                value={current.align}
                onChange={(e) =>
                  setImages({
                    ...images,
                    [src]: {
                      ...current,
                      align: e.target.value as ImageLayout["align"],
                    },
                  })
                }
              >
                <option value="left">左对齐</option>
                <option value="center">居中</option>
                <option value="right">右对齐</option>
              </select>
              <label>
                图注
                <input
                  maxLength={300}
                  value={current.caption}
                  onChange={(e) =>
                    setImages({
                      ...images,
                      [src]: { ...current, caption: e.target.value },
                    })
                  }
                />
              </label>
            </div>
          )}
          <EditorContent editor={editor} />
        </>
      )}
    </>
  );
}
