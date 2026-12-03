import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { IRBlock } from "../components/DocumentPage";
import { ReviewGaps } from "../components/ReviewGaps";
import type { ReviewDraft } from "../components/ReviewQueue";

const texts = ["题目", "回答开头", "    代码缩进", "回答末尾", "另一道题？"];
const blocks = new Map(
  texts.map((raw_text, i) => {
    const id = String(i);
    const block: IRBlock = {
      id,
      raw_text,
      page: i > 1 ? 2 : 1,
      order: i,
      kind: "text",
      chapter_path: [],
      regions: [],
    };
    return [id, block];
  }),
);
const draft: ReviewDraft = {
  id: "1",
  title: texts[0],
  question_block_ids: ["0"],
  answer_block_ids: ["1", "3"],
  category_id: null,
  tags: [],
  answer: texts[1] + "\n" + texts[3],
  gap_suggestions: [
    {
      block_ids: ["2", "3"],
      first_page: 2,
      last_page: 2,
      reason: "inside_answer",
    },
    {
      block_ids: ["4"],
      first_page: 2,
      last_page: 2,
      reason: "possible_question",
    },
  ],
};
it("only appends unassigned answer evidence in reading order and keeps possible new questions separate", () => {
  const change = vi.fn();
  const locate = vi.fn();
  render(
    <ReviewGaps
      draft={draft}
      blocks={blocks}
      available={new Set(["2", "4"])}
      change={change}
      locate={locate}
    />,
  );
  fireEvent.click(screen.getByText(/待核对的答案片段/));
  fireEvent.click(screen.getByRole("button", { name: "把这段原文加入答案" }));
  expect(change).toHaveBeenCalledWith({
    answer_block_ids: ["1", "2", "3"],
    answer: texts.slice(1, 4).join("\n"),
  });
  fireEvent.click(screen.getByText(/可能是另一道题/));
  expect(
    screen.getAllByRole("button", { name: "把这段原文加入答案" }),
  ).toHaveLength(1);
  fireEvent.click(screen.getAllByRole("button", { name: "定位这段原文" })[1]);
  expect(locate).toHaveBeenCalledWith("4");
});
it("keeps a human revision intact when adding a missed passage", () => {
  const change = vi.fn();
  render(
    <ReviewGaps
      draft={{ ...draft, answer: "我保存的解释" }}
      blocks={blocks}
      available={new Set(["2"])}
      change={change}
      locate={() => {}}
    />,
  );
  fireEvent.click(screen.getByText(/待核对的答案片段/));
  fireEvent.click(
    screen.getByRole("button", { name: "保留整理稿并在末尾附上原文" }),
  );
  expect(change).toHaveBeenCalledWith({
    answer_block_ids: ["1", "2", "3"],
    answer: "我保存的解释\n\n    代码缩进",
  });
});
it("only replaces an unedited draft answer when the reviewer explicitly chooses the referenced footnote", () => {
  const change = vi.fn();
  const note = {
    ...draft,
    gap_suggestions: [
      {
        reason: "source_footnote" as const,
        marker: "7",
        reference_block_id: "0",
        first_page: 2,
        last_page: 2,
        block_ids: ["2"],
      },
    ],
  };
  const { rerender } = render(
    <ReviewGaps
      draft={note}
      blocks={blocks}
      available={new Set(["2"])}
      change={change}
      locate={() => {}}
    />,
  );
  fireEvent.click(screen.getByText(/题干引用的脚注 7/));
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "仅用脚注作来源答案" }));
  expect(change).toHaveBeenCalledWith({
    answer_block_ids: ["2"],
    answer: texts[2],
  });
  rerender(
    <ReviewGaps
      draft={{ ...note, answer: "人工整理稿" }}
      blocks={blocks}
      available={new Set(["2"])}
      change={change}
      locate={() => {}}
    />,
  );
  expect(
    screen.queryByRole("button", { name: "仅用脚注作来源答案" }),
  ).toBeNull();
});

it("keeps detached prose optional and preserves the edited answer when restoring it", () => {
  const change = vi.fn();
  render(
    <ReviewGaps
      draft={{
        ...draft,
        answer: "人工整理",
        gap_suggestions: [
          {
            reason: "detached_prose",
            block_ids: ["2"],
            first_page: 2,
            last_page: 2,
          },
        ],
      }}
      blocks={blocks}
      available={new Set(["2"])}
      change={change}
      locate={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByText(/脚注之外的正文/));
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "保留整理稿并在末尾附上原文" }),
  );
  expect(change).toHaveBeenCalledWith({
    answer_block_ids: ["1", "2", "3"],
    answer: "人工整理\n\n" + texts[2],
  });
});
