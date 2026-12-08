import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ContentRelations } from "../components/ContentRelations";
import ContentList, { ContentEditor } from "../pages/Content";
import { TasksPage } from "../pages/Planning";
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  download: vi.fn(),
  refresh: vi.fn(),
  upload: vi.fn(),
}));
vi.mock("../lib/api", () => ({
  ...mocks,
  params: (data: Record<string, unknown>) =>
    new URLSearchParams(
      Object.entries(data)
        .filter(
          ([, value]) => value !== undefined && value !== null && value !== "",
        )
        .map(([key, value]) => [key, String(value)]),
    ).toString(),
}));
vi.mock("../components/markdown/Editor", () => ({
  MarkdownEditor: ({
    value,
    onChange,
    label = "Markdown 正文",
  }: {
    value: string;
    onChange: (value: string) => void;
    label?: string;
  }) => (
    <textarea
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}));
const record = (overrides: Record<string, unknown> = {}) => ({
  id: 1,
  version: 1,
  kind: "interview",
  title: "原创面试记录",
  body: "面试正文",
  answer: "",
  oral_answer: "",
  explanation: "",
  followups: "",
  code: "",
  personal_notes: "",
  pitfalls: "",
  category_id: null,
  tags: [],
  difficulty: "easy",
  frequency: 3,
  source: "",
  visibility: "private",
  status: "draft",
  pinned: false,
  sort_order: 0,
  extra: {},
  attachment_ids: [],
  is_published_summary: false,
  ...overrides,
});
const linkedTask = {
  id: 4,
  title: "复习线程同步",
  body: "回顾互斥锁",
  status: "todo",
  priority: "medium",
  estimated_minutes: 25,
  due_date: null,
  content_id: 1,
  plan_id: null,
  parent_id: null,
  category_id: null,
  recurrence: null,
  sort_order: 0,
};
let current = record();
function shell(
  children: React.ReactNode,
  entry = "/workspace/editor/1",
  client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  }),
) {
  client.setQueryData(["categories"], { items: [], total: 0 });
  client.setQueryData(["plans"], { items: [], total: 0 });
  return render(
    <QueryClientProvider client={client}>
      <Tooltip.Provider>
        <MemoryRouter initialEntries={[entry]}>{children}</MemoryRouter>
      </Tooltip.Provider>
    </QueryClientProvider>,
  );
}
function editor() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(["content-detail", "1"], current);
  shell(
    <Routes>
      <Route path="/workspace/editor/:id" element={<ContentEditor />} />
    </Routes>,
    "/workspace/editor/1",
    client,
  );
}
beforeEach(() => {
  vi.clearAllMocks();
  current = record();
  mocks.refresh.mockResolvedValue(undefined);
  mocks.api.mockImplementation(async (path: string) => {
    if (path === "/content/1") return current;
    if (path === "/content/1/publication-check")
      return {
        content_id: 1,
        version: current.version,
        published: current.visibility === "public",
        attachments: [],
        blockers: [],
        warnings: [],
        public_url: "/interviews/1",
      };
    if (path === "/content/2")
      return record({
        id: 2,
        kind: "question",
        title: "互斥锁为什么保护临界区",
      });
    if (path === "/content/3")
      return record({ id: 3, kind: "note", title: "并发学习笔记" });
    if (path === "/v3/practice/presets") return [];
    if (path === "/tasks/4") return linkedTask;
    return { items: [], total: 0 };
  });
  mocks.patch.mockImplementation(
    async (path: string, payload: Record<string, unknown>) =>
      path === "/content/1"
        ? (current = {
            ...current,
            ...payload,
            version: Number(payload.version) + 1,
          })
        : { due: payload.due },
  );
});
describe("private interview and sanitized summary controls", () => {
  it("keeps the original interview private and omits read-only capability from saves", async () => {
    editor();
    await waitFor(() =>
      expect(screen.getByLabelText("公开权限")).toBeDisabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith(
        "/content/1",
        expect.objectContaining({ visibility: "private" }),
      ),
    );
    expect(mocks.patch.mock.calls[0][1]).not.toHaveProperty(
      "is_published_summary",
    );
  });
  it("can withdraw and republish only a separately sanitized summary", async () => {
    current = record({
      is_published_summary: true,
      visibility: "public",
      status: "published",
    });
    editor();
    const visibility = await screen.findByLabelText("公开权限");
    await waitFor(() => expect(visibility).toBeEnabled());
    fireEvent.change(visibility, { target: { value: "private" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith(
        "/content/1",
        expect.objectContaining({ visibility: "private", version: 1 }),
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "保存" })).toBeEnabled(),
    );
    fireEvent.change(visibility, { target: { value: "public" } });
    fireEvent.click(
      await screen.findByRole("button", { name: "确认公开发布" }),
    );
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenLastCalledWith(
        "/content/1",
        expect.objectContaining({ visibility: "public", version: 2 }),
      ),
    );
    expect(screen.queryByText("整理为独立公开经验")).not.toBeInTheDocument();
  });
});
describe("persisted knowledge and task links", () => {
  it("resolves names, keeps working URLs, and adds an interview question to review without resetting history", async () => {
    shell(
      <ContentRelations
        allowReview
        extra={{
          related_ids: [2],
          related_question_ids: [2],
          related_note_ids: [3],
          related_task_ids: [4],
        }}
      />,
    );
    const question = await screen.findByRole("link", {
      name: "互斥锁为什么保护临界区",
    });
    expect(question).toHaveAttribute("href", "/workspace/editor/2");
    expect(screen.getByRole("link", { name: "并发学习笔记" })).toHaveAttribute(
      "href",
      "/workspace/editor/3",
    );
    expect(screen.getByRole("link", { name: "复习线程同步" })).toHaveAttribute(
      "href",
      "/workspace/tasks?task=4",
    );
    expect(
      screen.getAllByRole("link", { name: "互斥锁为什么保护临界区" }),
    ).toHaveLength(1);
    fireEvent.click(
      screen.getByRole("button", { name: "加入复习 互斥锁为什么保护临界区" }),
    );
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith("/reviews/2", {
        suspended: false,
        due: expect.any(String),
      }),
    );
    expect(Number.isFinite(Date.parse(mocks.patch.mock.calls[0][1].due))).toBe(
      true,
    );
    expect(mocks.patch.mock.calls[0][1]).not.toHaveProperty("reset");
    expect(await screen.findByText("已加入今日复习")).toBeInTheDocument();
  });
  it("opens a linked task instead of dropping its ID on the task list", async () => {
    function Location() {
      const location = useLocation();
      return <output data-testid="location">{location.search}</output>;
    }
    shell(
      <>
        <Location />
        <Routes>
          <Route path="/workspace/tasks" element={<TasksPage />} />
        </Routes>
      </>,
      "/workspace/tasks?task=4&plan=8",
    );
    expect(
      await screen.findByRole("dialog", { name: "编辑学习任务" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("任务标题")).toHaveValue("复习线程同步");
    expect(
      screen.getByRole("link", { name: "打开关联内容 #1" }),
    ).toHaveAttribute("href", "/workspace/editor/1");
    fireEvent.click(screen.getByRole("button", { name: "关闭" }));
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("?plan=8"),
    );
  });
  it("refreshes relation IDs and version after creating an interview task", async () => {
    mocks.post.mockImplementation(async () => {
      current = record({ version: 2, extra: { related_task_ids: [4] } });
      return linkedTask;
    });
    editor();
    fireEvent.click(
      await screen.findByRole("button", { name: "创建学习任务" }),
    );
    fireEvent.change(screen.getByLabelText("新内容标题"), {
      target: { value: "复习线程同步" },
    });
    fireEvent.click(screen.getByRole("button", { name: "确认创建" }));
    expect(
      await screen.findByRole("link", { name: "复习线程同步" }),
    ).toHaveAttribute("href", "/workspace/tasks?task=4");
    fireEvent.change(screen.getByLabelText("标题"), {
      target: { value: "已经建立关联的复盘" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() =>
      expect(mocks.patch).toHaveBeenCalledWith(
        "/content/1",
        expect.objectContaining({
          version: 2,
          extra: { related_task_ids: [4] },
        }),
      ),
    );
  });
});

describe("responsive content categories", () => {
  it("holds pagination until the pending search has a page count", async () => {
    const result = {
      items: [record({ kind: "note", title: "筛选结果" })],
      total: 60,
    };
    let finishSearch: (() => void) | undefined;
    mocks.api.mockImplementation(async (path: string) => {
      if (!path.startsWith("/content?")) return { items: [], total: 0 };
      if (!new URLSearchParams(path.split("?")[1]).has("q")) return result;
      return new Promise((resolve) => {
        finishSearch = () => resolve({ ...result, total: 1 });
      });
    });
    shell(<ContentList forcedKind="note" />, "/workspace/content/note");
    const next = await screen.findByRole("button", { name: "下一页" });
    await waitFor(() => expect(next).toBeEnabled());
    fireEvent.change(screen.getByLabelText("搜索内容"), {
      target: { value: "筛选" },
    });
    expect(next).toBeDisabled();
    await waitFor(() => expect(finishSearch).toBeDefined());
    expect(next).toBeDisabled();
    finishSearch!();
    await screen.findByRole("button", { name: /筛选结果/ });
    expect(next).toBeDisabled();
  });

  it("keeps a personal answer in progress while the filtered list is loading", async () => {
    const question = record({ kind: "question", title: "稳定的答案编辑" });
    const results = { items: [question], total: 1 };
    let finishSearch: (() => void) | undefined;
    mocks.api.mockImplementation(async (path: string) => {
      if (path === "/answers/1") return { entries: [], reflections: [] };
      if (path === "/content/1") return question;
      if (path.startsWith("/content?")) {
        if (!new URLSearchParams(path.split("?")[1]).has("q")) return results;
        return new Promise((resolve) => {
          finishSearch = () => resolve(results);
        });
      }
      return { items: [], total: 0 };
    });
    shell(<ContentList forcedKind="question" />, "/workspace/content/question");
    const row = await screen.findByRole("button", { name: /稳定的答案编辑/ });
    fireEvent.change(screen.getByLabelText("搜索内容"), {
      target: { value: question.title },
    });
    fireEvent.click(row);
    fireEvent.click(await screen.findByRole("tab", { name: "我的答案" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "撰写我的答案" }),
    );
    const editor = await screen.findByLabelText("编辑答案正文");
    fireEvent.change(editor, { target: { value: "继续撰写的私有答案" } });
    await waitFor(() => expect(finishSearch).toBeDefined());
    expect(editor).toBeInTheDocument();
    finishSearch!();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: /稳定的答案编辑/ }),
      ).toBeVisible(),
    );
    expect(screen.getByLabelText("编辑答案正文")).toHaveValue(
      "继续撰写的私有答案",
    );
  });

  it("offers hierarchical category selection on the initial list and resets pagination", async () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    mocks.api.mockImplementation(async (path: string) => {
      if (path === "/categories")
        return {
          items: [
            { id: 10, name: "系统基础", parent_id: null },
            { id: 11, name: "并发与线程", parent_id: 10 },
          ],
          total: 2,
        };
      if (path.startsWith("/content?")) {
        const parameters = new URLSearchParams(path.split("?")[1]);
        return {
          items: [record({ kind: "question", title: "原创并发题" })],
          total: parameters.has("category_id") ? 1 : 60,
        };
      }
      return { items: [], total: 0 };
    });
    render(
      <QueryClientProvider client={client}>
        <Tooltip.Provider>
          <MemoryRouter initialEntries={["/workspace/content/question"]}>
            <ContentList forcedKind="question" />
          </MemoryRouter>
        </Tooltip.Provider>
      </QueryClientProvider>,
    );
    const selector = await screen.findByRole("combobox", { name: "分类筛选" });
    await screen.findByRole("option", { name: "— 并发与线程" });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "下一页" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(await screen.findByText("第 2 页")).toBeInTheDocument();
    fireEvent.change(selector, { target: { value: "11" } });
    await waitFor(() =>
      expect(mocks.api).toHaveBeenCalledWith(
        expect.stringMatching(/category_id=11.*page=1(?:&|$)/),
        { signal: expect.any(AbortSignal) },
      ),
    );
    expect(selector).toHaveValue("11");
    expect(screen.getByText("第 1 页")).toBeInTheDocument();
    fireEvent.change(selector, { target: { value: "" } });
    await waitFor(() => expect(selector).toHaveValue(""));
    client.clear();
  });
});
