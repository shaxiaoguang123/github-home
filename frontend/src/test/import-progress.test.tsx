import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import {
  ImportProgress,
  type ImportJobProgress,
} from "../components/ImportProgress";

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
  expect(screen.getByText("部分页面待重识别")).toHaveAttribute(
    "data-state",
    "attention",
  );
  expect(
    container.querySelector('[data-state="attention"] b'),
  ).toHaveTextContent("解析原文");
});

it("surfaces formatting review even after questions have been imported", () => {
  render(
    <ImportProgress
      job={{
        ...completed,
        extraction: { ...completed.extraction!, format_review: 1 },
      }}
    />,
  );
  expect(screen.getByText("Markdown 格式待核对")).toHaveAttribute(
    "data-state",
    "attention",
  );
  expect(screen.getByText(/1 待核对/)).toBeVisible();
});

it("keeps a fully completed import in the completed state", () => {
  render(<ImportProgress job={completed} />);
  expect(screen.getByText("已入库")).toHaveAttribute("data-state", "done");
});

it("distinguishes paused dispatch from an in-flight request", () => {
  const running = {
    ...completed,
    status: "ready",
    result_ids: [],
    scopes: [{ state: "paused" }],
    extraction: { ...completed.extraction!, status: "running", done: 0 },
  };
  const { rerender } = render(<ImportProgress job={running} />);
  expect(screen.getByText("暂停派发 · 已开始的模型任务仍在处理")).toBeVisible();
  const stage = within(screen.getByLabelText("导入进度"))
    .getByText("拆题分类")
    .closest("li");
  expect(stage).toHaveAttribute("aria-current", "step");

  rerender(
    <ImportProgress
      job={{
        ...running,
        extraction: { ...running.extraction, status: "queued" },
      }}
    />,
  );
  expect(screen.getByText("暂停派发")).toBeVisible();
  expect(stage).toHaveAttribute("data-state", "waiting");
  expect(stage).not.toHaveAttribute("aria-current");
});

it("shows recognition already in progress while dispatch is paused", () => {
  render(
    <ImportProgress
      job={{
        ...completed,
        status: "processing",
        scopes: [{ state: "paused" }],
        extraction: undefined,
      }}
    />,
  );
  expect(screen.getByText("暂停派发 · 原文识别仍在处理")).toBeVisible();
  const stage = within(screen.getByLabelText("导入进度"))
    .getByText("解析原文")
    .closest("li");
  expect(stage).toHaveAttribute("aria-current", "step");
});

it("shows running child groups during a pause but not after cancellation", () => {
  const running = {
    ...completed,
    status: "ready",
    scopes: [{ state: "paused" }],
    extraction: {
      ...completed.extraction!,
      status: "queued",
      done: 0,
      parallel_running: 1,
    },
  };
  const { rerender } = render(<ImportProgress job={running} />);
  expect(screen.getByText("暂停派发 · 已开始的模型任务仍在处理")).toBeVisible();
  const stage = within(screen.getByLabelText("导入进度"))
    .getByText("拆题分类")
    .closest("li");
  expect(stage).toHaveAttribute("aria-current", "step");
  rerender(
    <ImportProgress job={{ ...running, scopes: [{ state: "cancelled" }] }} />,
  );
  expect(screen.getByText("已停止剩余处理")).toBeVisible();
  expect(stage).not.toHaveAttribute("aria-current");
});

it("shows running and queued formatting and answer jobs separately during a pause", () => {
  const job = {
    ...completed,
    scopes: [{ state: "paused" }],
    extraction: {
      ...completed.extraction!,
      formatting: 2,
      format_running: 1,
      waiting_answers: 2,
      running_answers: 1,
    },
  };
  const { rerender } = render(<ImportProgress job={job} />);
  expect(screen.getByText("暂停派发 · 已开始的模型任务仍在处理")).toBeVisible();
  const stages = screen.getByLabelText("导入进度");
  const formatting = within(stages).getByText("格式审查").closest("li")!;
  const answer = within(stages).getByText("补充答案").closest("li")!;
  expect(formatting).toHaveAttribute("aria-current", "step");
  expect(formatting).toHaveTextContent("1 处理中 · 1 等待");
  expect(answer).toHaveAttribute("aria-current", "step");
  expect(answer).toHaveTextContent("1 处理中 · 1 等待");

  rerender(
    <ImportProgress
      job={{
        ...job,
        extraction: {
          ...job.extraction,
          format_running: 0,
          running_answers: 0,
        },
      }}
    />,
  );
  expect(screen.getByText("暂停派发")).toBeVisible();
  expect(formatting).toHaveAttribute("data-state", "waiting");
  expect(answer).toHaveAttribute("data-state", "waiting");
});
