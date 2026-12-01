import type { IRBlock } from "./DocumentPage";
import type { ReviewDraft } from "./ReviewQueue";
import { Button } from "./ui";

export function ReviewGaps({
  draft,
  blocks,
  available,
  change,
  locate,
}: {
  draft: ReviewDraft;
  blocks: Map<string, IRBlock>;
  available: Set<string>;
  change: (patch: Partial<ReviewDraft>) => void;
  locate: (id: string) => void;
}) {
  const text = (ids: string[]) =>
    ids.map((id) => blocks.get(id)!.raw_text).join("\n");
  return draft.gap_suggestions?.map((gap) => {
    const ids = gap.block_ids.filter(
      (id) => available.has(id) && blocks.has(id),
    );
    if (!ids.length) return null;
    const pages = [...new Set(ids.map((id) => blocks.get(id)!.page))];
    const canAppend = ["inside_answer", "before_next_question"].includes(
      gap.reason,
    );
    const edited = draft.answer !== text(draft.answer_block_ids);
    return (
      <details className="sr-gap" key={ids[0]}>
        <summary>
          {gap.reason === "possible_question"
            ? "可能是另一道题"
            : gap.reason === "check_layout"
              ? "核对页图位置"
              : "待核对的答案片段"}{" "}
          · 第 {pages.join("、")} 页 · {ids.length} 块
        </summary>
        <pre>{text(ids)}</pre>
        <div className="sr-controls">
          <Button variant="ghost" size="sm" onClick={() => locate(ids[0])}>
            定位这段原文
          </Button>
          {canAppend && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                const combined = [
                  ...new Set([...draft.answer_block_ids, ...ids]),
                ].sort((a, b) => blocks.get(a)!.order - blocks.get(b)!.order);
                change({
                  answer_block_ids: combined,
                  answer: edited
                    ? [draft.answer, text(ids)].filter(Boolean).join("\n\n")
                    : text(combined),
                });
              }}
            >
              {edited ? "保留整理稿并在末尾附上原文" : "把这段原文加入答案"}
            </Button>
          )}
        </div>
      </details>
    );
  });
}
