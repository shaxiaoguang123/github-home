import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { ImportProgress, type ImportJobProgress } from "../components/ImportProgress";

const completed: ImportJobProgress = {
  status: "imported",
  progress: 100,
  page_count: 3,
  result_ids: [1],
  extraction: {
    status: "completed",
    done: 1,
    total: 1,
    stage: "拆题",
    pending: 0,
    audit_requested: false,
    generate_requested: false,
    extracting_done: 1,
    extracting_total: 1,
    failed_answers: [],
    waiting_answers: 0,
    completed_answers: 0,
  },
};

it("keeps a partially recognized import in the attention state", () => {
  const { container } = render(
    <ImportProgress job={{ ...completed, failed_pages: [2] }} />,
  );
  expect(screen.getByText("部分页面待重识别")).toHaveAttribute("data-state", "attention");
  expect(container.querySelector('[data-state="attention"] b')).toHaveTextContent("解析原文");
});

it("surfaces formatting review even after questions have been imported", () => {
  render(
    <ImportProgress
      job={{ ...completed, extraction: { ...completed.extraction!, format_review: 1 } }}
    />,
  );
  expect(screen.getByText("Markdown 格式待核对")).toHaveAttribute("data-state", "attention");
  expect(screen.getByText(/1 待核对/)).toBeVisible();
});

it("keeps a fully completed import in the completed state", () => {
  render(<ImportProgress job={completed} />);
  expect(screen.getByText("已入库")).toHaveAttribute("data-state", "done");
});
