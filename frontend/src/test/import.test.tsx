import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ImportPage from "../pages/Import";

// These tests exercise editor state and API payloads only. Real OCR and the full
// upload pipeline are covered by backend/tests/test_imports.py and browser E2E.
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
  refresh: vi.fn(),
  upload: vi.fn(),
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

const page = (number: number, text: string) => ({
  number,
  text,
  corrected_text: text,
  method: "native-pdf",
  blocks: [],
  confidence: null,
  preview_url: null,
});
const sample = (id = 1) => ({
  id,
  filename: `Original-${id}.txt`,
  status: "ready",
  progress: 100,
  error: "",
  pages: [page(1, "First extracted page"), page(2, "Second extracted page")],
  drafts: [],
  options: {},
  raw_text: "",
  corrected_text: "",
  result_ids: [],
});

function mount(job = sample()) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(["import", String(job.id)], job);
  client.setQueryData(["categories"], { items: [], total: 0 });
  render(
    <QueryClientProvider client={client}>
      <Tooltip.Provider>
        <MemoryRouter initialEntries={[`/workspace/import/${job.id}`]}>
          <Link to="/workspace/import/2">Other document</Link>
          <Routes>
            <Route path="/workspace/import/:id" element={<ImportPage />} />
          </Routes>
        </MemoryRouter>
      </Tooltip.Provider>
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.patch.mockResolvedValue({});
  mocks.post.mockResolvedValue({ drafts: [] });
  mocks.refresh.mockResolvedValue(undefined);
  mocks.api.mockImplementation(async (path: string) =>
    path.endsWith("/stages")
      ? { jobs: [], scopes: [], pages: [] }
      : path.includes("/format?")
        ? { items: [], total: 0, counts: { passed: 0, waiting: 0, review: 0 } }
        : path === "/categories"
          ? { items: [], total: 0 }
          : sample(Number(path.split("/").pop())),
  );
});
afterEach(cleanup);

describe("OCR correction state", () => {
  it("keeps retry and cancel unavailable until the previous action finishes refreshing", async () => {
    let finishRefresh!: () => void;
    mocks.refresh.mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finishRefresh = resolve;
      }),
    );
    const job = sample();
    // Retrying an unconfirmed import returns its own ID; a different ID opens a new task.
    mocks.post.mockResolvedValueOnce({ ...job, status: "queued" });
    const client = mount(job);
    const retry = await screen.findByRole("button", {
      name: "重新识别",
    });
    fireEvent.click(retry);
    await waitFor(() => expect(mocks.refresh).toHaveBeenCalledOnce());
    expect(retry).toBeDisabled();
    expect(screen.getByRole("button", { name: "重新识别本页" })).toBeDisabled();

    // The refetch can publish a queued job before the entire refresh resolves.
    // The new Cancel button must reflect the same pending action, so a real
    // click is never silently swallowed by the handler's busy guard.
    act(() =>
      client.setQueryData(["import", "1"], { ...job, status: "queued" }),
    );
    const cancel = await screen.findByRole("button", { name: "取消任务" });
    expect(cancel).toBeDisabled();
    fireEvent.click(cancel);
    expect(mocks.post).toHaveBeenCalledTimes(1);
    await act(async () => finishRefresh());
    await waitFor(() => expect(cancel).toBeEnabled());
    fireEvent.click(cancel);
    await waitFor(() =>
      expect(mocks.post).toHaveBeenLastCalledWith(
        "/import/1/cancel",
        undefined,
      ),
    );
    expect(mocks.post).toHaveBeenCalledTimes(2);
  });

  it("keeps the current source page when manually creating a question", async () => {
    mount();
    fireEvent.change(await screen.findByLabelText("原始资料页码"), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByLabelText("拆分方式"), {
      target: { value: "manual" },
    });
    fireEvent.change(screen.getByLabelText("选择需要建立题目的文本"), {
      target: { value: "A question selected from page two" },
    });
    fireEvent.click(screen.getByRole("button", { name: "拆分预览" }));
    await waitFor(() =>
      expect(mocks.post).toHaveBeenCalledWith("/import/1/split", {
        mode: "manual",
        pattern: undefined,
        text: "A question selected from page two",
        source_page: 2,
      }),
    );
  });

  it("retains manual recovery text when a failed document has no completed pages", async () => {
    mount({
      ...sample(),
      status: "failed",
      pages: [],
      error: "Document parse failure",
    });
    const input = await screen.findByLabelText("校对文本");
    fireEvent.change(input, {
      target: { value: "Recovered manually from the original source" },
    });
    expect((input as HTMLTextAreaElement).value).toBe(
      "Recovered manually from the original source",
    );
    fireEvent.click(screen.getByRole("button", { name: "保存校对" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith("/import/1", {
        pages: [
          {
            number: 1,
            corrected_text: "Recovered manually from the original source",
          },
        ],
        corrected_text: "Recovered manually from the original source",
      }),
    );
  });

  it("saves corrected source text as well as page corrections", async () => {
    mount();
    const input = await screen.findByLabelText("校对文本");
    fireEvent.change(input, { target: { value: "Manually corrected RAII" } });
    fireEvent.click(screen.getByRole("button", { name: "保存校对" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith("/import/1", {
        pages: [
          { number: 1, corrected_text: "Manually corrected RAII" },
          { number: 2, corrected_text: "Second extracted page" },
        ],
        corrected_text: "Manually corrected RAII\n\nSecond extracted page",
      }),
    );
  });

  it("preserves unsaved edits on background refetch and reloads a completed retry", async () => {
    const job = sample();
    const client = mount(job);
    fireEvent.change(await screen.findByLabelText("校对文本"), {
      target: { value: "Unsaved correction" },
    });
    act(() =>
      client.setQueryData(["import", "1"], {
        ...job,
        updated_at: "new timestamp",
      }),
    );
    expect(
      (screen.getByLabelText("校对文本") as HTMLTextAreaElement).value,
    ).toBe("Unsaved correction");
    act(() =>
      client.setQueryData(["import", "1"], {
        ...job,
        status: "processing",
        options: { retry_count: 1 },
      }),
    );
    await waitFor(() => expect(screen.queryByLabelText("校对文本")).toBeNull());
    act(() =>
      client.setQueryData(["import", "1"], {
        ...job,
        options: { retry_count: 1 },
        pages: [page(1, "New actual recognition result")],
      }),
    );
    await waitFor(() =>
      expect(
        (screen.getByLabelText("校对文本") as HTMLTextAreaElement).value,
      ).toBe("New actual recognition result"),
    );
  });

  it("resets page selection when navigating from a multi-page to a one-page file", async () => {
    const client = mount();
    client.setQueryData(["import", "2"], {
      ...sample(2),
      pages: [page(1, "One-page document")],
    });
    fireEvent.change(await screen.findByLabelText("原始资料页码"), {
      target: { value: "1" },
    });
    expect(
      (screen.getByLabelText("校对文本") as HTMLTextAreaElement).value,
    ).toBe("Second extracted page");
    fireEvent.click(screen.getByRole("link", { name: "Other document" }));
    await waitFor(() =>
      expect(
        (screen.getByLabelText("校对文本") as HTMLTextAreaElement).value,
      ).toBe("One-page document"),
    );
    expect(
      (screen.getByLabelText("原始资料页码") as HTMLSelectElement).value,
    ).toBe("0");
  });
});
