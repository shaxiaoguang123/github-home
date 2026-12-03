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
    const footnote = gap.reason === "source_footnote";
    const ids = gap.block_ids.filter(
      (id) =>
        blocks.has(id) &&
        (available.has(id) ||
          (footnote && draft.answer_block_ids.includes(id))),
    );
    if (footnote && ids.length !== gap.block_ids.length) return null;
    const newIds = ids.filter((id) => !draft.answer_block_ids.includes(id));
    if (
      footnote &&
      newIds.length === 0 &&
      ids.length === draft.answer_block_ids.length
    )
      return null;
    if (!ids.length) return null;
    const pages = [...new Set(ids.map((id) => blocks.get(id)!.page))];
    const canAppend = [
      "inside_answer",
      "before_next_question",
      "before_footnote",
      "detached_prose",
      "source_footnote",
    ].includes(gap.reason);
    const edited = draft.answer !== text(draft.answer_block_ids);
    return (
      <details className="sr-gap" key={ids[0]}>
        <summary>
          {
            {
              source_footnote: `题干引用的脚注 ${gap.marker || ""} · 核对其是否为答案`,
              before_footnote: "脚注前的答案尾段",
              detached_prose: "脚注之外的正文，核对是否也属于答案",
              possible_question: "可能是另一道题",
              check_layout: "核对页图位置",
              inside_answer: "待核对的答案片段",
              before_next_question: "待核对的答案片段",
            }[gap.reason]
          }{" "}
          · 第 {pages.join("、")} 页 · {ids.length} 块
        </summary>
        <pre>{text(ids)}</pre>
        <div className="sr-controls">
          {gap.reference_block_id && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => locate(gap.reference_block_id!)}
            >
              定位题干标记
            </Button>
          )}
          <Button variant="ghost" size="sm" onClick={() => locate(ids[0])}>
            定位这段原文
          </Button>
          {gap.reason === "source_footnote" &&
            !edited &&
            draft.answer_block_ids.length > 0 && (
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  change({ answer_block_ids: ids, answer: text(ids) })
                }
              >
                仅用脚注作来源答案
              </Button>
            )}
          {canAppend && newIds.length > 0 && (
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
                    ? [draft.answer, text(newIds)].filter(Boolean).join("\n\n")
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
