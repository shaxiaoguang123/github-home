import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PracticePage } from "../pages/Practice";
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
  refresh: vi.fn(),
}));
vi.mock("../lib/api", () => mocks);
vi.mock("../components/markdown/Editor", () => ({
  MarkdownEditor: ({
    value,
    onChange,
    label,
  }: {
    value: string;
    onChange: (value: string) => void;
    label: string;
  }) => (
    <textarea
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}));
const session = {
  id: 7,
  status: "active",
  mode: "recall",
  position: 0,
  questions: [
    {
      id: 4,
      title: "一次原创主动回忆测试",
      body: "说明你的理解",
      answer: "参考内容",
      difficulty: "easy",
      tags: [],
    },
  ],
  question_ids: [4],
  answers: [{ content_id: 4, answer: "之前保存的回答", duration_seconds: 30 }],
};
function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(["practice", "7"], session);
  client.setQueryData(["categories"], { items: [], total: 0 });
  render(
    <QueryClientProvider client={client}>
      <Tooltip.Provider>
        <MemoryRouter initialEntries={["/workspace/practice?session=7"]}>
          <PracticePage />
        </MemoryRouter>
      </Tooltip.Provider>
    </QueryClientProvider>,
  );
  return client;
}
beforeEach(() => {
  vi.clearAllMocks();
  mocks.api.mockImplementation(async (path: string) =>
    path === "/v3/practice/presets" ? [] : session,
  );
  mocks.patch.mockResolvedValue({});
  mocks.post.mockImplementation(
    async (_path: string, body: { answer: string }) => ({ answer: body }),
  );
  mocks.refresh.mockResolvedValue(undefined);
});
describe("durable practice answers", () => {
  it("saves a changed answer automatically and preserves already recorded time", async () => {
    mount();
    const answer = await screen.findByLabelText("我的回答");
    await waitFor(() => expect(answer).toHaveValue("之前保存的回答"));
    fireEvent.change(answer, { target: { value: "刷新前写下的新理解" } });
    await waitFor(
      () =>
        expect(mocks.post).toHaveBeenCalledWith(
          "/practice/7/answer",
          expect.objectContaining({
            content_id: 4,
            answer: "刷新前写下的新理解",
            duration_seconds: expect.any(Number),
          }),
        ),
      { timeout: 1800 },
    );
    expect(mocks.post.mock.calls[0][1].duration_seconds).toBeGreaterThanOrEqual(
      30,
    );
    expect(await screen.findByRole("status")).toHaveTextContent("已自动保存");
  });
  it("retries a failed time checkpoint without changing the answer", async () => {
    mocks.post.mockRejectedValueOnce(new Error("offline"));
    mount();
    const answer = await screen.findByLabelText("我的回答");
    await waitFor(() => expect(answer).toHaveValue("之前保存的回答"));
    const descriptor = Object.getOwnPropertyDescriptor(document, "visibilityState");
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    try {
      fireEvent(document, new Event("visibilitychange"));
      await waitFor(() => expect(screen.getAllByRole("status")[0]).toHaveTextContent("计时保存失败，稍后重试"));
      fireEvent(document, new Event("visibilitychange"));
      await waitFor(() => expect(screen.getAllByRole("status")[0]).toHaveTextContent("已保存"));
      expect(mocks.post.mock.calls[1][0]).toBe("/v3/practice/7/time");
      expect(mocks.post.mock.calls[1][1]).not.toHaveProperty("answer");
      expect(answer).toHaveValue("之前保存的回答");
    } finally {
      if (descriptor) Object.defineProperty(document, "visibilityState", descriptor);
      else delete (document as { visibilityState?: string }).visibilityState;
    }
  });
  it("can complete an unrated round without an out-of-range position", async () => {
    mount();
    await screen.findByLabelText("我的回答");
    fireEvent.click(screen.getByRole("button", { name: "完成本轮练习" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith("/practice/7", {
        status: "completed",
      }),
    );
    expect(mocks.post).toHaveBeenCalledWith(
      "/practice/7/answer",
      expect.objectContaining({ content_id: 4, answer: "之前保存的回答" }),
    );
  });
  it("does not leave the question or pause the session after a failed save", async () => {
    mocks.post.mockRejectedValue(new Error("Connection unavailable"));
    mount();
    await screen.findByLabelText("我的回答");
    fireEvent.click(screen.getByRole("button", { name: "稍后继续" }));
    await screen.findByText(/保存失败，请手动重试/);
    expect(mocks.patch).not.toHaveBeenCalled();
    expect(screen.getByLabelText("我的回答")).toBeInTheDocument();
  });
  it("queues final saving after an older automatic save", async () => {
    let resolveFirst: (value: unknown) => void = () => {};
    mocks.post.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirst = resolve;
        }),
    );
    mount();
    const answer = await screen.findByLabelText("我的回答");
    fireEvent.change(answer, { target: { value: "较早的自动草稿" } });
    await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce(), {
      timeout: 1800,
    });
    fireEvent.change(answer, { target: { value: "最新答案必须最后写入" } });
    fireEvent.click(screen.getByRole("button", { name: "保存回答" }));
    expect(mocks.post).toHaveBeenCalledOnce();
    await act(async () =>
      resolveFirst({ answer: { answer: "较早的自动草稿" } }),
    );
    await waitFor(() => expect(mocks.post).toHaveBeenCalledTimes(2));
    expect(mocks.post.mock.calls[1][1].expected_answer).toBe("较早的自动草稿");
    expect(mocks.post.mock.calls[1][1].answer).toBe("最新答案必须最后写入");
  });
});
