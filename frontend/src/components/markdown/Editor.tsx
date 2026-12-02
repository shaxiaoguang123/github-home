import { useEffect, useState, useRef, useMemo } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { markdown } from "@codemirror/lang-markdown";
import { EditorView, keymap } from "@codemirror/view";
import { searchKeymap, openSearchPanel } from "@codemirror/search";
import {
  Bold,
  Heading2,
  Code,
  ImagePlus,
  Maximize2,
  Minimize2,
  Table,
  Search,
  PanelLeft,
  Eye,
  Pencil,
  WandSparkles,
} from "lucide-react";
import { applySourceEdit, editorText, sourceOffsets } from "./sourceText";
import { SelectionAssistant, type NoteScope } from "./SelectionAssistant";
import { Markdown } from "./Renderer";
import { Button, IconButton, cn } from "../ui";
import { useResolvedTheme, errorToast, toast } from "../../lib/store";
import { upload } from "../../lib/api";
function EditorPreview({ value, split }: { value: string; split: boolean }) {
  const [delayed, setDelayed] = useState<string | null>(() =>
    split && value.length >= 50000 ? null : value,
  );
  useEffect(() => {
    if (!split) return;
    const timer = setTimeout(
      () => setDelayed(value),
      value.length >= 50000 ? 800 : 160,
    );
    return () => clearTimeout(timer);
  }, [split, value]);
  const shown = split ? delayed : value;
  return (
    <div className="editor-preview" aria-busy={shown !== value}>
      {shown !== value && (
        <span className="muted preview-pending">预览待更新</span>
      )}
      {shown !== null && <Markdown content={shown || "*预览会显示在这里。*"} />}
    </div>
  );
}

export function MarkdownEditor({
  value,
  onChange,
  label = "Markdown 正文",
  minHeight = "360px",
  onSave,
  compact = false,
  noteScope,
}: {
  value: string;
  onChange: (v: string) => void;
  label?: string;
  minHeight?: string;
  onSave?: () => void;
  compact?: boolean;
  noteScope?: NoteScope;
}) {
  const [mode, setMode] = useState<"edit" | "split" | "preview">(
    compact ? "edit" : "split",
  );
  const [fullscreen, setFullscreen] = useState(false);
  const [selected, setSelected] = useState<{
    start: number;
    quote: string;
  } | null>(null);
  const region = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  function toggleFullscreen(next: boolean) {
    const dialog = region.current;
    if (!dialog) return;
    if (next)
      opener.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
    dialog.close();
    if (next) {
      dialog.showModal();
      view.current?.focus();
    } else {
      dialog.show();
      opener.current?.focus();
    }
    setFullscreen(next);
  }
  const theme = useResolvedTheme();
  const current = useRef({ value, onChange, onSave });
  current.current = { value, onChange, onSave };
  const view = useRef<EditorView | null>(null),
    fileRef = useRef<HTMLInputElement>(null);
  function insert(before: string, after = "") {
    const v = view.current;
    if (v) {
      const { from, to } = v.state.selection.main;
      v.dispatch({
        changes: {
          from,
          to,
          insert: before + v.state.sliceDoc(from, to) + after,
        },
        selection: { anchor: from + before.length },
      });
      v.focus();
    } else current.current.onChange(current.current.value + before + after);
  }
  async function addFile(file: File) {
    try {
      const result = await upload(file);
      insert(
        `\n${file.type.startsWith("image/") ? "!" : ""}[${file.name.replaceAll("[", "").replaceAll("]", "")}](/api/files/${result.id}/download)\n`,
      );
      toast("图片已上传");
    } catch (e) {
      errorToast(e);
    }
  }
  const addFileRef = useRef(addFile);
  addFileRef.current = addFile;
  const extensions = useMemo(
    () => [
      EditorView.contentAttributes.of({ "aria-label": label }),
      markdown(),
      EditorView.lineWrapping,
      keymap.of([
        ...searchKeymap,
        {
          key: "Mod-s",
          run: () => {
            current.current.onSave?.();
            return true;
          },
        },
      ]),
      EditorView.domEventHandlers({
        paste: (event) => {
          const file = Array.from(event.clipboardData?.files || []).find((f) =>
            f.type.startsWith("image/"),
          );
          if (file) {
            event.preventDefault();
            void addFileRef.current(file);
            return true;
          }
          return false;
        },
        drop: (event) => {
          const file = event.dataTransfer?.files?.[0];
          if (file) {
            event.preventDefault();
            void addFileRef.current(file);
            return true;
          }
          return false;
        },
      }),
    ],
    [label],
  );
  return (
    <dialog
      open
      ref={region}
      role={fullscreen ? "dialog" : "group"}
      aria-label={fullscreen ? label + "全屏编辑" : label + "编辑区"}
      onCancel={(event) => {
        event.preventDefault();
        toggleFullscreen(false);
      }}
      className={cn(
        "markdown-editor",
        fullscreen && "editor-fullscreen",
        compact && "editor-compact",
      )}
    >
      <div className="editor-toolbar">
        <div className="toolbar-group">
          {noteScope && mode !== "preview" && (
            <IconButton
              label="AI 选区助手"
              onClick={() => {
                if (selected) {
                  setSelected(null);
                  return;
                }
                const editor = view.current;
                if (!editor) return;
                const { from, to } = editor.state.selection.main;
                const offset = sourceOffsets(value, editor.state.doc);
                setSelected({
                  start: Array.from(value.slice(0, offset(from))).length,
                  quote: value.slice(offset(from), offset(to)),
                });
              }}
            >
              <WandSparkles size={16} />
            </IconButton>
          )}
          <IconButton label="二级标题" onClick={() => insert("## ")}>
            <Heading2 size={16} />
          </IconButton>
          <IconButton label="加粗" onClick={() => insert("**", "**")}>
            <Bold size={16} />
          </IconButton>
          <IconButton
            label="代码块"
            onClick={() => insert("\n```cpp\n", "\n```\n")}
          >
            <Code size={16} />
          </IconButton>
          <IconButton
            label="插入表格"
            onClick={() =>
              insert("\n| 标题 | 内容 |\n| --- | --- |\n|  |  |\n")
            }
          >
            <Table size={16} />
          </IconButton>
          <IconButton label="上传图片" onClick={() => fileRef.current?.click()}>
            <ImagePlus size={16} />
          </IconButton>
          <IconButton
            label="查找与替换"
            onClick={() => view.current && openSearchPanel(view.current)}
          >
            <Search size={16} />
          </IconButton>
          <input
            hidden
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={(e) => {
              if (e.target.files?.[0]) void addFile(e.target.files[0]);
            }}
          />
        </div>
        <div className="toolbar-group">
          <IconButton
            label="编辑模式"
            aria-pressed={mode === "edit"}
            onClick={() => setMode("edit")}
          >
            <Pencil size={16} />
          </IconButton>
          <IconButton
            label="左右分栏"
            aria-pressed={mode === "split"}
            onClick={() => setMode("split")}
          >
            <PanelLeft size={16} />
          </IconButton>
          <IconButton
            label="预览模式"
            aria-pressed={mode === "preview"}
            onClick={() => setMode("preview")}
          >
            <Eye size={16} />
          </IconButton>
          <IconButton
            label={fullscreen ? "退出全屏" : "全屏编辑"}
            onClick={() => toggleFullscreen(!fullscreen)}
          >
            {fullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
          </IconButton>
        </div>
      </div>
      {noteScope && selected && mode !== "preview" && (
        <SelectionAssistant
          scope={noteScope}
          source={value}
          view={view}
          {...selected}
          close={() => setSelected(null)}
        />
      )}
      <div className={cn("editor-panels", `editor-${mode}`)}>
        {mode !== "preview" && (
          <div className="editor-code">
            <CodeMirror
              value={editorText(value)}
              aria-label={label}
              height={fullscreen ? "calc(100vh - 100px)" : undefined}
              minHeight={minHeight}
              extensions={extensions}
              theme={theme}
              onCreateEditor={(v) => {
                view.current = v;
              }}
              onChange={(next, update) => {
                const raw = applySourceEdit(
                  current.current.value,
                  update.startState.doc,
                  update.changes,
                  next,
                );
                current.current.value = raw;
                onChange(raw);
              }}
              basicSetup={{
                lineNumbers: !compact,
                foldGutter: !compact,
                highlightActiveLine: true,
                autocompletion: false,
              }}
            />
          </div>
        )}
        {mode !== "edit" && (
          <EditorPreview value={value} split={mode === "split"} />
        )}
      </div>
      <div className="editor-status">
        <span>Markdown</span>
        <span>{value.length.toLocaleString()} 字符</span>
        <span>⌘ / Ctrl + S 保存</span>
        {fullscreen && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => toggleFullscreen(false)}
          >
            完成
          </Button>
        )}
      </div>
    </dialog>
  );
}
