import { useState } from "react";
import { MapPin, Undo2, X } from "lucide-react";
import type { IRBlock } from "./DocumentPage";
import { Markdown } from "./markdown/Renderer";
import { Button } from "./ui";

export function AnswerBlocks({
  ids,
  removed,
  blocks,
  edited,
  locate,
  toggle,
}: {
  ids: string[];
  removed: string[];
  blocks: Map<string, IRBlock>;
  edited: boolean;
  locate: (id: string) => void;
  toggle: (id: string, restore: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  if (!ids.length && !removed.length) return null;
  const detached = new Set(removed);
  const entries = open
    ? [...ids, ...removed]
        .map((id) => blocks.get(id)!)
        .sort((a, b) => a.order - b.order)
    : [];
  return (
    <details
      className="sr-answer-blocks"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>
        答案原文 · {ids.length} 块
        {removed.length > 0 && ` · 已移出 ${removed.length} 块`}
      </summary>
      {edited && (
        <p className="muted" role="status">
          {ids.length === 1
            ? "整理稿已编辑。移出最后一块前，请先复制并清空整理稿，或关联其他原文。"
            : "调整原文会保留已编辑的整理稿，请同步核对文字。"}
        </p>
      )}
      <ol>
        {entries.map((b) => {
          const restore = detached.has(b.id);
          const ref = `第 ${b.page} 页 · 块 ${b.order}`;
          return (
            <li key={b.id} data-removed={restore}>
              <div>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`定位${ref}`}
                  onClick={() => locate(b.id)}
                >
                  <MapPin size={15} aria-hidden />
                  {ref}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={!restore && edited && ids.length === 1}
                  aria-label={`${restore ? "撤销移出" : "移出答案"} · ${ref}`}
                  onClick={() => toggle(b.id, restore)}
                >
                  {restore ? (
                    <Undo2 size={15} aria-hidden />
                  ) : (
                    <X size={15} aria-hidden />
                  )}
                  {restore ? "撤销移出" : "移出答案"}
                </Button>
              </div>
              {b.kind === "image" ? (
                <Markdown content={b.raw_text} />
              ) : (
                <p>{b.raw_text}</p>
              )}
            </li>
          );
        })}
      </ol>
    </details>
  );
}
