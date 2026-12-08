import { createPortal } from "react-dom";
import { Folding, Outline } from "./Outline";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Markdown } from "@tiptap/markdown";
import Image from "@tiptap/extension-image";
import Mathematics from "@tiptap/extension-mathematics";
import { TableKit } from "@tiptap/extension-table";
import {
  NodeSelection,
  Selection,
  TextSelection,
  type Transaction,
} from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { upload } from "../../lib/api";
import { errorToast } from "../../lib/store";
import { layout, imageStyle, type ImageLayout } from "./imageLayout";
import { Button } from "../ui";
import { FormulaEditor, mathOptions, type FormulaKind } from "./FormulaEditor";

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
    /<(?:[a-z][^<>\n]*>|[!/])|!\[[^\]]*\]\((?!\/api\/files\/\d+\/download)/i.test(value)
  );
}
function currentMarkdown(editor: Editor) {
  const { doc } = editor.state;
  const markdown = editor.getMarkdown();
  if (
    doc.lastChild?.type.name === "paragraph" &&
    doc.lastChild.content.size === 0 &&
    doc.childCount > 1 &&
    doc.child(doc.childCount - 2).type.name === "blockMath"
  ) {
    // Tiptap leaves a trailing paragraph to type in after an ending formula.
    return markdown.replace(/\n\n$/, "");
  }
  return markdown;
}

function syncNativeTextSelection(view: EditorView) {
  if (view.isDestroyed || view.composing || !view.hasFocus()) return;
  const range = view.dom.ownerDocument.getSelection();
  if (
    !range?.anchorNode ||
    !range.focusNode ||
    !view.dom.contains(range.anchorNode) ||
    !view.dom.contains(range.focusNode)
  )
    return;
  const anchor = view.posAtDOM(range.anchorNode, range.anchorOffset);
  const head = view.posAtDOM(range.focusNode, range.focusOffset);
  const selection = TextSelection.between(
    view.state.doc.resolve(anchor),
    view.state.doc.resolve(head),
  );
  if (!selection.eq(view.state.selection))
    view.dispatch(view.state.tr.setSelection(selection));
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
  const [draggingImage, setDraggingImage] = useState(false);
  const nativeBoundaryCleanup = useRef<(() => void) | null>(null);
  const [formula, setFormula] = useState<{
    kind: FormulaKind;
    latex: string;
    pos?: number;
    document: Editor["state"]["doc"];
  } | null>(null);
  const last = useRef<string | null>(null),
    file = useRef<HTMLInputElement>(null);
  const sourceVersion = useRef(0);
  const visualActive = useRef(false);
  visualActive.current = !raw && !blocked;
  const actions = useRef({ insert, save, openFormula, move });
  actions.current = { insert, save, openFormula, move };
  const documentExtensions = useMemo(
    () => [
      ...extensions,
      Mathematics.configure({
        katexOptions: { ...mathOptions, throwOnError: false },
        inlineOptions: { onClick: (_node, pos) => actions.current.openFormula("inline", pos) },
        blockOptions: { onClick: (_node, pos) => actions.current.openFormula("block", pos) },
      }),
    ],
    [],
  );
  const editor = useEditor({
    extensions: documentExtensions,
    content: value,
    contentType: "markdown",
    shouldRerenderOnTransaction: true,
    onUpdate: ({ editor: e }) => {
      last.current = currentMarkdown(e);
      change(last.current);
    },
    editorProps: {
      attributes: { class: "markdown v3-document", "aria-label": "文档正文" },
      handleDOMEvents: {
        keydown: (view, event) => {
          clearNativeBoundary();
          if (
            !event.isComposing &&
            !view.composing &&
            ["Home", "End"].includes(event.key)
          ) {
            // Register only while a native boundary key is held. The event's
            // view is mounted; a React effect may run before Tiptap has a view.
            const document = view.dom.ownerDocument;
            const window = document.defaultView;
            const syncBoundarySelection = () => syncNativeTextSelection(view);
            // selectionchange may precede keyup. Capture the intentional native
            // caret before recent-focus recovery restores the previous range.
            document.addEventListener("selectionchange", syncBoundarySelection, true);
            window?.addEventListener("blur", clearNativeBoundary);
            nativeBoundaryCleanup.current = () => {
              document.removeEventListener("selectionchange", syncBoundarySelection, true);
              window?.removeEventListener("blur", clearNativeBoundary);
            };
          }
          return false;
        },
        keyup: (view, event) => {
          if (!["Home", "End"].includes(event.key)) return false;
          clearNativeBoundary();
          // Keyup can arrive before selectionchange. Read the browser's actual
          // result, retaining native wrapped-line and Shift/Ctrl/Meta semantics.
          if (!event.isComposing) syncNativeTextSelection(view);
          return false;
        },
        blur: () => {
          clearNativeBoundary();
          return false;
        },
        compositionstart: () => {
          clearNativeBoundary();
          return false;
        },
      },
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
  function clearNativeBoundary() {
    nativeBoundaryCleanup.current?.();
    nativeBoundaryCleanup.current = null;
  }
  useEffect(() => {
    // Do not access editor.view during mount or teardown. Tiptap can briefly
    // expose an editor without a mounted view when React remounts the document.
    return () => {
      nativeBoundaryCleanup.current?.();
      nativeBoundaryCleanup.current = null;
    };
  }, [editor]);
  useLayoutEffect(() => {
    if (!editor || value === last.current) return;
    const initial = last.current === null;
    if (!initial) sourceVersion.current++;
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
    block(currentMarkdown(editor) !== value);
  }, [editor, value]);
  function openFormula(kind: FormulaKind, pos?: number) {
    if (!editor) return;
    const document = editor.state.doc;
    const node = pos === undefined ? null : document.nodeAt(pos);
    setFormula({ kind, latex: node?.attrs.latex || "", pos, document });
  }
  function applyFormula(latex: string) {
    if (!editor || !formula) return;
    if (editor.state.doc !== formula.document) {
      setFormula(null);
      errorToast(new Error("正文已变化，请重新选择公式位置"));
      return;
    }
    const { kind, pos } = formula;
    const commands = editor.commands;
    const applied =
      kind === "inline"
        ? pos === undefined
          ? commands.insertInlineMath({ latex })
          : commands.updateInlineMath({ latex, pos })
        : pos === undefined
          ? commands.insertBlockMath({ latex })
          : commands.updateBlockMath({ latex, pos });
    if (!applied) {
      errorToast(new Error("无法在此位置应用公式"));
      return;
    }
    setFormula(null);
    commands.focus();
  }
  async function insert(f: File) {
    if (!editor || !/^image\/(png|jpeg|webp)$/.test(f.type)) {
      errorToast(new Error("请选择 PNG、JPEG 或 WebP 图片"));
      return;
    }
    let position: number | null = editor.state.selection.from;
    const revision = sourceVersion.current;
    // An upload may finish after the user has moved the caret or edited preceding blocks.
    function followEdits({ transaction }: { transaction: Transaction }) {
      if (position === null) return;
      const mapped = transaction.mapping.mapResult(position, -1);
      position = mapped.deletedAcross ? null : mapped.pos;
    }
    editor.on("transaction", followEdits);
    try {
      const a = await upload(f);
      if (editor.isDestroyed) return;
      if (position === null || !visualActive.current || revision !== sourceVersion.current) {
        errorToast(new Error("图片已上传，原插入位置已变化"));
        return;
      }
      const inserted = editor.commands.insertContentAt(
        position,
        { type: "image", attrs: { src: "/api/files/" + a.id + "/download", alt: "图片" } },
        { updateSelection: editor.state.selection.from === position },
      );
      if (!inserted) errorToast(new Error("当前位置无法插入图片"));
    } catch (e) {
      errorToast(e);
    } finally {
      editor.off("transaction", followEdits);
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
  useEffect(() => {
    if (!editor || editor.isDestroyed || raw || blocked) return;
    const root = editor.view.dom;
    let pending: {
      id: number;
      x: number;
      y: number;
      position: number;
      document: Editor["state"]["doc"];
      active: boolean;
      timer: ReturnType<typeof setTimeout>;
    } | null = null;

    function clear() {
      if (pending) clearTimeout(pending.timer);
      pending = null;
      setDraggingImage(false);
    }
    function start(event: TouchEvent) {
      if (pending || event.touches.length !== 1 || !(event.target instanceof HTMLImageElement)) return;
      const image = event.target;
      if (image.parentElement !== root) return;
      const touch = event.touches[0];
      const position = editor!.view.posAtDOM(image, 0);
      const document = editor!.state.doc;
      if (document.nodeAt(position)?.type.name !== "image") return;
      pending = {
        id: touch.identifier, x: touch.clientX, y: touch.clientY, position, document, active: false,
        timer: setTimeout(() => {
          if (!pending || editor!.isDestroyed || editor!.state.doc !== pending.document) {
            clear();
            return;
          }
          pending.active = true;
          editor!.view.dispatch(editor!.state.tr.setSelection(NodeSelection.create(pending.document, pending.position)));
          setDraggingImage(true);
        }, 500),
      };
    }
    function moving(event: TouchEvent) {
      if (!pending) return;
      const touch = Array.from(event.touches).find((item) => item.identifier === pending?.id);
      if (!touch || event.touches.length !== 1) {
        clear();
        return;
      }
      if (pending.active) event.preventDefault();
      else if (Math.hypot(touch.clientX - pending.x, touch.clientY - pending.y) > 10) clear();
    }
    function end(event: TouchEvent) {
      if (!pending) return;
      const touch = Array.from(event.changedTouches).find((item) => item.identifier === pending?.id);
      if (touch && pending.active && editor!.state.doc === pending.document) {
        event.preventDefault();
        const box = root.getBoundingClientRect();
        if (touch.clientX >= box.left && touch.clientX <= box.right && touch.clientY >= box.top && touch.clientY <= box.bottom) {
          const point = editor!.view.posAtCoords({ left: touch.clientX, top: touch.clientY });
          const selection = editor!.state.selection;
          if (point && selection instanceof NodeSelection && selection.from === pending.position) {
            const target = Math.min(editor!.state.doc.childCount - 1, editor!.state.doc.resolve(point.pos).index(0));
            actions.current.move(target - selection.$from.index(0));
          }
        }
      }
      clear();
    }
    function contextMenu(event: Event) {
      if (pending?.active) event.preventDefault();
    }
    root.addEventListener("touchstart", start);
    root.addEventListener("touchmove", moving, { passive: false });
    root.addEventListener("touchend", end, { passive: false });
    root.addEventListener("touchcancel", clear);
    root.addEventListener("contextmenu", contextMenu);
    return () => {
      if (pending) clearTimeout(pending.timer);
      root.removeEventListener("touchstart", start);
      root.removeEventListener("touchmove", moving);
      root.removeEventListener("touchend", end);
      root.removeEventListener("touchcancel", clear);
      root.removeEventListener("contextmenu", contextMenu);
    };
  }, [editor, raw, blocked]);
  const selected = editor?.state.selection;
  const selectedMath = selected instanceof NodeSelection ? selected.node.type.name : "";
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
          {draggingImage && <p role="status">移动图片，松开手指放置</p>}
          {formula && (
            <FormulaEditor
              kind={formula.kind}
              initial={formula.latex}
              close={() => setFormula(null)}
              save={applyFormula}
            />
          )}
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
            {(selectedMath === "inlineMath" || selectedMath === "blockMath") && (
              <button
                type="button"
                onClick={() => openFormula(selectedMath === "blockMath" ? "block" : "inline", selected?.from)}
              >
                编辑公式
              </button>
            )}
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
                <button type="button" onClick={() => openFormula("inline")}>
                  行内公式
                </button>
                <button type="button" onClick={() => openFormula("block")}>
                  块级公式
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
