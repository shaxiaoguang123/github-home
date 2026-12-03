import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { OwnershipSummary } from "../components/PromptSamples";

it("separates ordered answers, repeats, missed questions and spurious questions in saved evaluations", () => {
  const item = (question: string, ...answers: string[]) => ({
    question,
    answers,
  });
  const expected = {
    questions: [
      item("q1", "a", "b"),
      item("q2", "c"),
      item("q3"),
      item("q4", "d"),
    ],
  };
  const result = {
    questions: [
      item("q1", "b", "a"),
      item("q2", "c", "c"),
      item("q4", "d"),
      item("extra"),
    ],
  };
  render(
    <OwnershipSummary
      metrics={{
        matched_questions: 3,
        expected_questions: 4,
        extra_questions: 1,
        missing_answers: 0,
        extra_answers: 1,
        misassigned_blocks: 0,
        cross_total: 0,
        cross_complete: 0,
      }}
      sample={{ expected, inputs: { blocks: [["c", "原文片段"]] } }}
      result={result}
    />,
  );
  expect(screen.getByText(/答案完整 1 \/ 3/)).toHaveTextContent(
    "无答案保持为空 0 / 1",
  );
  const list = screen.getByRole("list", { name: "逐题差异" });
  for (const text of [
    "答案顺序有误",
    "重复收录 c · 原文片段",
    "漏识别整题",
    "多识别了一道题",
  ])
    expect(list).toHaveTextContent(text);
  expect(list).not.toHaveTextContent("q4");
});
