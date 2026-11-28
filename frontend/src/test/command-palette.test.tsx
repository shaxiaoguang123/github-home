import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CommandPalette } from "../components/CommandPalette";
import { useUI } from "../lib/store";

// Component tests use explicit API substitutes. Browser/endpoint authorization
// is independently verified against the real application in E2E/backend tests.
const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/api")>()),
  api: mocks.api,
}));

function Location() {
  return (
    <output data-testid="current-location">{useLocation().pathname}</output>
  );
}

function mount(path = "/workspace", authenticated = true) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(
    ["auth"],
    authenticated ? { username: "synthetic-admin" } : null,
  );
  render(
    <QueryClientProvider client={client}>
      <Tooltip.Provider>
        <MemoryRouter initialEntries={[path]}>
          <CommandPalette />
          <Location />
        </MemoryRouter>
      </Tooltip.Provider>
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  useUI.setState({ command: true });
  mocks.api.mockResolvedValue({ items: [] });
});

describe("grouped command search", () => {
  it("keeps matching management actions available while content search is pending", async () => {
    let resolveSearch: (value: { items: [] }) => void = () => {};
    mocks.api.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSearch = resolve;
        }),
    );
    mount();
    const input = screen.getByRole("combobox", { name: "全局搜索" });
    fireEvent.change(input, { target: { value: "OCR" } });
    await waitFor(() =>
      expect(mocks.api).toHaveBeenCalledWith("/search?q=OCR"),
    );
    const actions = screen.getByRole("group", { name: "管理操作" });
    expect(within(actions).getAllByRole("option")).toHaveLength(1);
    expect(
      within(actions).getByRole("option", { name: "导入 PDF 与图片" }),
    ).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("正在搜索内容");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/workspace/import",
    );
    expect(useUI.getState().command).toBe(false);
    await act(async () => resolveSearch({ items: [] }));
  });

  it("groups interleaved types and navigates one shared action/result order", async () => {
    mocks.api.mockResolvedValue({
      items: [
        { id: 11, kind: "note", title: "笔记 A", url: "/workspace/editor/11" },
        {
          id: 12,
          kind: "article",
          title: "笔记文章",
          url: "/workspace/editor/12",
        },
        { id: 13, kind: "note", title: "笔记 B", url: "/workspace/editor/13" },
        {
          id: 14,
          kind: "task",
          title: "笔记整理任务",
          url: "/workspace/tasks",
        },
      ],
    });
    mount();
    const input = screen.getByRole("combobox", { name: "全局搜索" });
    fireEvent.change(input, { target: { value: "笔记" } });
    const notes = await screen.findByRole("group", { name: "技术笔记" });
    expect(within(notes).getAllByRole("option")).toHaveLength(2);
    expect(
      within(screen.getByRole("group", { name: "博客文章" })).getAllByRole(
        "option",
      ),
    ).toHaveLength(1);
    expect(
      within(screen.getByRole("group", { name: "学习任务" })).getAllByRole(
        "option",
      ),
    ).toHaveLength(1);
    expect(
      within(screen.getByRole("group", { name: "管理操作" })).getByRole(
        "option",
        { name: "新建技术笔记" },
      ),
    ).toBeVisible();
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "ArrowDown" });
    const secondNote = within(notes).getByRole("option", { name: /笔记 B/ });
    expect(secondNote).toHaveAttribute("aria-selected", "true");
    expect(input).toHaveAttribute("aria-activedescendant", secondNote.id);
    fireEvent.keyDown(input, { key: "ArrowUp" });
    expect(
      within(notes).getByRole("option", { name: /笔记 A/ }),
    ).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/workspace/editor/13",
    );
  });

  it.each(["/", "/workspace"])(
    "does not grant anonymous management access from route %s",
    async (path) => {
      sessionStorage.setItem(
        "margin-search-private",
        JSON.stringify([{ title: "私有历史标记", url: "/workspace/settings" }]),
      );
      sessionStorage.setItem(
        "margin-search-public",
        JSON.stringify([
          { title: "误存的管理入口", url: "/workspace/settings" },
        ]),
      );
      mount(path, false);
      expect(
        screen.queryByRole("group", { name: "管理操作" }),
      ).not.toBeInTheDocument();
      expect(screen.queryByText("私有历史标记")).not.toBeInTheDocument();
      expect(screen.queryByText("误存的管理入口")).not.toBeInTheDocument();
      fireEvent.change(screen.getByRole("combobox", { name: "全局搜索" }), {
        target: { value: "设置" },
      });
      await waitFor(() =>
        expect(mocks.api).toHaveBeenCalledWith(
          "/public/search?q=%E8%AE%BE%E7%BD%AE",
        ),
      );
      expect(
        mocks.api.mock.calls.some(([url]) => url.startsWith("/search?")),
      ).toBe(false);
      expect(
        screen.queryByRole("option", { name: "网站与公开设置" }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("group", { name: "管理操作" }),
      ).not.toBeInTheDocument();
    },
  );

  it("cannot open a stale result during debounce and recovers from an empty keyboard list", async () => {
    mocks.api.mockResolvedValue({
      items: [
        {
          id: 31,
          kind: "note",
          title: "旧查询结果",
          url: "/workspace/editor/31",
        },
      ],
    });
    mount();
    const input = screen.getByRole("combobox", { name: "全局搜索" });
    fireEvent.change(input, { target: { value: "needle" } });
    await screen.findByRole("option", { name: /旧查询结果/ });
    fireEvent.change(input, { target: { value: "unmatched-new-query" } });
    expect(
      screen.queryByRole("option", { name: /旧查询结果/ }),
    ).not.toBeInTheDocument();
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      /^\/workspace$/,
    );
    fireEvent.change(input, { target: { value: "导入" } });
    expect(
      screen.getByRole("option", { name: "导入 PDF 与图片" }),
    ).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/workspace/import",
    );
  });

  it("opens an allowed public recent result using its saved URL", () => {
    sessionStorage.setItem(
      "margin-search-public",
      JSON.stringify([{ title: "公开笔记", kind: "note", url: "/notes/27" }]),
    );
    mount("/", false);
    fireEvent.click(screen.getByRole("option", { name: /公开笔记/ }));
    expect(screen.getByTestId("current-location")).toHaveTextContent(
      "/notes/27",
    );
    expect(useUI.getState().command).toBe(false);
  });
});
