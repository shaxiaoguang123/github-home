import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { QuestionReader } from "../components/QuestionReader";
import type { Content } from "../lib/types";

vi.mock("../components/AnswerLibrary", () => ({
  AnswerLibrary: ({ questionId }: { questionId: number }) => (
    <section aria-label="答案库">
      <details>
        <summary>题目来源</summary>题目 {questionId}
      </details>
    </section>
  ),
}));
vi.mock("../components/KnowledgeLinks", () => ({
  KnowledgeLinks: ({ contentId }: { contentId: number }) => (
    <section aria-label="知识引用">资料 {contentId}</section>
  ),
}));
vi.mock("../components/ContentRelations", () => ({
  ContentRelations: () => null,
}));
vi.mock("../components/markdown/Deferred", () => ({
  Markdown: ({ content }: { content: string }) => <p>{content}</p>,
}));

describe("question reader reconciliation", () => {
  it("keeps a single answer library and source section across record revalidation and switches", () => {
    const errors = vi
      .spyOn(console, "error")
      .mockImplementation(() => undefined);
    try {
      const item = {
        id: 29,
        kind: "question",
        title: "合成题目",
        body: "题干",
        tags: [],
        extra: {},
      } as unknown as Content;
      const { rerender } = render(<QuestionReader item={item} />);
      for (let index = 0; index < 12; index++) {
        rerender(
          <QuestionReader
            item={{
              ...item,
              id: index % 2 ? 29 : 30,
              tags: index % 3 ? ["资源管理"] : [],
              personal_notes: index % 2 ? "自己的笔记" : "",
              body: "更新后的题干 " + index,
            }}
          />,
        );
        expect(screen.getAllByRole("region", { name: "答案库" })).toHaveLength(
          1,
        );
        expect(screen.getAllByText("题目来源")).toHaveLength(1);
        expect(
          screen.getAllByRole("region", { name: "知识引用" }),
        ).toHaveLength(1);
      }
      expect(
        errors.mock.calls.filter((call) =>
          String(call[0]).includes("same key"),
        ),
      ).toEqual([]);
    } finally {
      errors.mockRestore();
    }
  });
});
